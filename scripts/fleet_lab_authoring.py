#!/usr/bin/env python3  # run with backend/.venv/bin/python
"""Rewrite scenario.yaml + check.sh for the GPU-fleet and AI-floor power labs from the specs below and the lab registry.

The task list (and so the guided steps) always comes from the registry, so the text cannot describe a task the grader does not
check. Consoles, category, XP and access flags already in each file are kept. Idempotent.
"""
from __future__ import annotations

import glob
import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

STUB = """#!/usr/bin/env bash
# Graded in-process from the simulated console state (see the lab registry in backend/apps/vmware_sim): every task true
# and every constraint holding. This stub only satisfies the scenario file contract.
exit 0
"""
ENV = {
    "maas": ("The MAAS console of a small GPU site: rack controller rack-1, VLANs mgmt (BMCs), pxe, storage and rack-b, servers "
             "with IPMI BMCs, and DC-Ops technicians who work on machines marked Broken."),
    "lxd": "The LXD console of a GPU host: instances infer-svc, batch-job and gpu-worker-1, profiles, networks and storage pools.",
    "packer": ("The Packer workspace (templates and the image pipeline with its scan and GPU sanity gates) beside the MAAS console "
               "that receives the image."),
    "dc": ("The datacenter floor: server service view, the BMC (user root, password calvin) and vendor cases. Select the server "
           "named in the ticket."),
}

# slug: (environment, symptom, [3 objectives], [4 hints], solution)
SPECS = {
    "ai-infra-maas-commission-h100": ("maas",
        "Every power query for h100-gpu-01 fails with an authentication error.",
        ["Correct the stored BMC password", "Commission and deploy ubuntu/jammy", "Place the node in the production pool"],
        ["Open h100-gpu-01 and run Check power. Read the exact error.",
         "`RMCP+ status: unauthorized password` is a credential problem, not a network one.",
         "The ticket gives the new password. Change only the password; the user stays `maas`.",
         "After commissioning, deploy, then set the resource pool from the machine list."],
        "Set the power password to the rotated value, Check power, Commission, Deploy ubuntu/jammy, set pool production."),
    "ai-infra-maas-commission-h200": ("maas",
        "h200-gpu-01 is Ready with the default flat disk layout and no /scratch filesystem.",
        ["Stripe the four NVMe drives (RAID 0)", "Format xfs and mount at /scratch", "Deploy ubuntu/jammy with that layout"],
        ["Open the machine's Storage tab. Which disks exist, and which one is the boot disk?",
         "The boot disk stays as it is; the scratch volume uses nvme0n1 to nvme3n1.",
         "Create a RAID of level 0 from the four NVMe drives, then format the new md device as xfs with mount point /scratch.",
         "Storage can only be changed while the machine is Ready, so build it before you deploy."],
        "Storage tab: create RAID 0 md0 from nvme0n1-nvme3n1, format xfs, mount /scratch. Deploy ubuntu/jammy."),
    "ai-infra-maas-commission-b300": ("maas",
        "Deployments of b300-gpu-01 with the GA kernel never finish.",
        ["Commission the node", "Deploy ubuntu/jammy with kernel hwe-22.04", "Tag the node inference"],
        ["Commission first, then read why a deployment fails in the machine's event log.",
         "New NICs often need a newer kernel than the release shipped with.",
         "The Deploy controls of a Ready machine have a Kernel selector.",
         "If a deployment already failed, release the machine and deploy again with the right kernel. Add the tag afterwards."],
        "Commission, choose kernel hwe-22.04, Deploy ubuntu/jammy, add tag inference."),
    "ai-infra-maas-commission-mi300x": ("maas",
        "MAAS has no custom/mi300x-jammy boot resource.",
        ["Upload custom/mi300x-jammy (amd64)", "Commission mi300x-gpu-01", "Deploy the custom image"],
        ["Look under Images: what can MAAS deploy today?",
         "A custom image is uploaded with its name starting `custom/`.",
         "Use architecture amd64/generic, the architecture of the node.",
         "Commission the node, then pick custom/mi300x-jammy when you deploy."],
        "Images: upload custom/mi300x-jammy (amd64/generic). Commission mi300x-gpu-01. Deploy custom/mi300x-jammy."),
    "ai-infra-maas-commission-a4000": ("maas",
        "a4000-gpu-ws has power type manual, so MAAS cannot power it on to commission it.",
        ["Configure IPMI power", "Commission and deploy ubuntu/jammy", "Move the node to the workstations pool"],
        ["Open the machine's configuration and look at the power type.",
         "`manual` means a person presses the button. This server has a BMC.",
         "Power type IPMI, address 10.20.0.103, user maas, the password from the ticket, driver LAN_2_0.",
         "Check power before you commission; set the pool afterwards."],
        "Set power type IPMI with the ticket's address and credentials, Commission, Deploy, set pool workstations."),
    "ai-infra-maas-commission-a6000": ("maas",
        "a6000-gpu-01 logged an uncorrectable ECC error in its BMC event log.",
        ["Replace the failed DIMM", "Prove memtester passes after the repair", "Deploy ubuntu/jammy"],
        ["Read the BMC system event log: it names the memory slot.",
         "DC-Ops only works on a machine that is Broken and powered off.",
         "Raise a replace-DIMM work order for the slot, mark the machine fixed and recommission (the hardware changed).",
         "Run hardware tests including memtester before deploying."],
        "Mark Broken, work order replace_dimm C2, Mark fixed, Commission, test with memtester, Deploy ubuntu/jammy."),
    "ai-infra-maas-pxe-full-lifecycle": ("maas",
        "Both new nodes get a DHCP lease and then time out on TFTP.",
        ["Restore TFTP on rack-1", "Commission both nodes", "Deploy ubuntu/jammy to both"],
        ["PXE is DHCP, then TFTP, then HTTP. Which step fails here?",
         "Controllers lists the services of each rack controller.",
         "Restart the dead service on rack-1; leave DHCP alone.",
         "Commission both nodes, wait for Ready, then deploy both."],
        "Controllers > rack-1: restart tftp. Commission h100-gpu-05 and h100-gpu-06. Deploy ubuntu/jammy to both."),
    "academy-ai-infra-001-learn-maas": ("maas",
        "gpu-node-01 is in Failed commissioning: no BMC answers at the address MAAS has.",
        ["Find the wrong power setting", "Get Check power to succeed", "Commission the node to Ready"],
        ["Read the commissioning result of the failed script.",
         "A node is controlled through its BMC. Which address is MAAS using?",
         "Compare it with the asset sheet in the ticket.",
         "Correct the power address, run Check power, then Commission."],
        "Set the power address to 10.20.0.106, Check power, Commission."),
    "academy-ai-infra-011-learn-maas-2": ("maas",
        "gpu-node-01 is Ready but locked, so it cannot be deployed.",
        ["Deploy ubuntu/noble with kernel ga-24.04", "Put the node in zone ai-row-a", "Lock it after deployment"],
        ["A locked machine refuses changes such as deploy and release.",
         "Unlock it from the machine's configuration.",
         "Pick the noble image and the ga-24.04 kernel in the deploy controls; set the zone from the machine list.",
         "Lock it again once it shows Deployed. A locked machine cannot be released or redeployed by mistake."],
        "Unlock, set zone ai-row-a, Deploy ubuntu/noble with ga-24.04, Lock."),
    "academy-ai-infra-021-learn-maas-3": ("maas",
        "MAAS cannot reach the BMC of gpu-node-02 although the credentials are right.",
        ["Get DC-Ops to restore the BMC link", "Commission the node", "Deploy ubuntu/jammy"],
        ["Run Check power and read whether it is an authentication or a reachability error.",
         "A dead management link cannot be fixed from software.",
         "Mark the machine Broken with a comment, then raise the restore-BMC-link work order.",
         "Mark fixed, Commission, then Deploy. Each step waits for the one before it to finish."],
        "Mark Broken, work order restore_bmc_link, Mark fixed, Commission, Deploy ubuntu/jammy."),
    "academy-ai-infra-031-learn-maas-4": ("maas",
        "gpu-node-02 is Deployed to team-research and still holds their data.",
        ["Release with secure (or full) erase", "Redeploy ubuntu/jammy", "Tag the node serving"],
        ["Releasing without erasing hands the next user the previous user's disks.",
         "The release controls have an erase option.",
         "Choose secure erase (quick erase only wipes the start and end of each disk).",
         "After the release finishes the node is Ready: deploy it and add the tag."],
        "Release with erase + secure erase, Deploy ubuntu/jammy, add tag serving."),
    "academy-ai-infra-002-build-lxd": ("lxd",
        "batch-job is stopped and limited to one CPU.",
        ["Snapshot batch-job before changing it", "Raise limits.cpu to 4", "Start it"],
        ["Open the batch-job instance and look at its configuration.",
         "Change control: snapshot first, change second.",
         "limits.cpu is an instance configuration key.",
         "Start the instance and confirm it receives an address."],
        "Snapshot batch-job, set limits.cpu=4, start it."),
    "ai-infra-lxd-cluster-gpu": ("lxd",
        "The host has only one GPU worker.",
        ["Launch gpu-worker-2", "Give it a GPU device", "Leave the other instances unchanged"],
        ["Look at how gpu-worker-1 is built. Compare its configuration and devices with a healthy GPU worker.",
         "Launch a new instance with exactly the name from the ticket.",
         "A container sees a GPU only through a device of type gpu.",
         "Add the device to gpu-worker-2, not to the existing worker."],
        "Launch gpu-worker-2, add a gpu device to it."),
    "ai-infra-lxd-gpu-passthrough-profile": ("lxd",
        "infer-svc is stopped and the gpu-passthrough profile has nvidia.runtime set to false.",
        ["Correct the gpu-passthrough profile", "Keep its GPU device", "Start infer-svc"],
        ["Instances inherit configuration from their profiles. Which profiles does infer-svc list?",
         "Open the profile and read its configuration keys.",
         "nvidia.runtime must be \"true\" so the driver libraries are passed into the container.",
         "Keep the profile attached and keep its GPU device, then start the instance."],
        "Edit profile gpu-passthrough: nvidia.runtime \"true\". Start infer-svc."),
    "ai-infra-lxd-gpu-passthrough-nvidia-smi": ("lxd",
        "batch-job is Running without any network device and has no IPv4 address.",
        ["Attach a NIC on lxdbr0", "Restart the instance", "Confirm it has an address"],
        ["Compare the devices of batch-job with those of a healthy instance.",
         "Without a nic device there is no interface to configure.",
         "Add a device of type nic on the lxdbr0 network.",
         "Restart the instance so it asks for an address."],
        "Add device eth1 (nic, network lxdbr0) to batch-job, restart it."),
    "academy-ai-infra-009-backup-chassis": ("dc",
        "esxi-02 reports PSU2 failed and power redundancy lost; it is still serving.",
        ["Hot-swap PSU2 with the server running", "Run a diagnostic after the swap", "Open a vendor case for the failed unit"],
        ["Select esxi-02 (R01-U14) and read its hardware health and event log.",
         "With one healthy supply the server keeps running: nothing needs to be powered off.",
         "The service view has a hot-swap action for each PSU.",
         "Run BMC diagnostics after the new supply is in, then open a vendor ticket for the power component."],
        "Service view: hot-swap PSU2. BMC: run diagnostics. Open a vendor ticket (power)."),
    "ai-infra-dcops-badge-dock-rma": ("dc",
        "esxi-02 is off with a failed PSU1.",
        ["Open a vendor case for the power fault", "Wait for the authorised part, then fit it", "Power the server on"],
        ["Read the server's event log to see which supply failed.",
         "Site policy: no part is fitted without an authorised vendor case.",
         "Open a ticket for the power component, then advance it until the part is shipped.",
         "Only then hot-swap PSU1 and power the server on from the BMC."],
        "Open vendor ticket (power), advance it to parts shipped, hot-swap PSU1, BMC power on."),
    "ai-infra-sxm-tray-donor-swap": ("dc",
        "gpu-node-01 is off, on extended rails, cover removed, cables out and PSU2 failed.",
        ["Replace PSU2", "Reconnect power and close the chassis", "Power the node on"],
        ["Walk the service state of gpu-node-01: rails, cover, cables, supplies.",
         "A server is reassembled in the reverse order it was opened.",
         "Replace the failed supply, reconnect the cables, close the cover and retract the rails.",
         "Power on from the BMC last. Reseat the tray and reconnect its cables before you do."],
        "Hot-swap PSU2, reconnect power, close cover, retract rails, BMC power on."),
    "academy-ai-infra-010-integration-packer": ("packer",
        "No GPU image exists in MAAS and gpu-node-01 has never been commissioned.",
        ["Pass the pipeline's scan and sanity gates", "Publish custom/h100-jammy to MAAS", "Deploy gpu-node-01 from it"],
        ["Open the Packer workspace and run the h100 pipeline; watch each job.",
         "A failed scan job offers a remediation: advance the job again after reading its log.",
         "Publish the artifact only when the gates are green.",
         "In MAAS commission gpu-node-01 and deploy custom/h100-jammy."],
        "Run the h100 pipeline until all gates pass, publish, commission gpu-node-01, deploy custom/h100-jammy."),
    "ai-infra-imagedev-gpu-sanity-suite": ("packer",
        "gpu-node-01 runs a custom/h100-jammy whose source is a manual upload.",
        ["Build the image through the pipeline with green gates", "Publish it over the hand upload", "Redeploy gpu-node-01"],
        ["Under Images, read where the current custom/h100-jammy came from.",
         "An image with the right name is not the same as a vetted image.",
         "Run the h100 pipeline to its publish gate and publish; the resource keeps its name.",
         "A deployed machine keeps the old image until it is released and deployed again."],
        "Run the h100 pipeline, publish, release gpu-node-01, deploy custom/h100-jammy."),
    "ai-infra-imagedev-cloud-init-gpu": ("packer",
        "The template's cloud-config neither blacklists nouveau nor configures NTP.",
        ["Add the nouveau blacklist file", "Enable NTP with ntp.ubuntu.com and keep nvidia-persistenced", "Ship and deploy the image"],
        ["Open the template in the Packer workspace and find the `#cloud-config` block.",
         "cloud-init has `write_files` (path, content) and `ntp` (enabled, servers) modules.",
         "Keep the YAML indentation of the block; do not remove the runcmd line for nvidia-persistenced.",
         "Run the pipeline again after editing: only a new build carries the change. Publish, then deploy."],
        "Add write_files for /etc/modprobe.d/blacklist-nouveau.conf (blacklist nouveau) and ntp {enabled: true, servers: "
        "[ntp.ubuntu.com]} to the cloud-config, run the pipeline, publish, deploy gpu-node-01 with custom/h100-jammy."),
}
COSTS = (0, 10, 25, 40, 60)


def build(old: dict, lab: dict, spec) -> dict:
    env, symptom, objectives, hints, solution = spec
    title = lab["title"]
    summary = "; ".join(objectives) + "."
    d = dict(old)
    for key in ("tags_note",):
        d.pop(key, None)
    d.update(title=title, graded_family="dcim" if env == "dc" else "fleet", summary=summary, initial_state=symptom)
    d["description"] = (
        f"TICKET: {lab['ticket']}\n\nENVIRONMENT: {ENV[env]}\n\nSYMPTOM: {symptom}\n\n"
        "HOW IT IS GRADED: every task in the checklist must be true on the live console state and every constraint (nothing "
        "outside the ticket disturbed) must hold. No marker file is read.\n\nLIMITATIONS: " + " ".join(lab["limitations"]))
    d["objectives"] = objectives
    d["hints"] = [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(zip(COSTS, [*hints, solution]))]
    d["guided_mode"] = {"authored": True, "enabled": True, "steps": [
        {"step": i, "task": t[0], "command": f"# task:{t[0]}", "next_on": "task_check", "title": t[1][:80],
         "instruction": f"{t[2]} Press Check this task when you are done; the check reads the live console state.",
         "expected_output": t[1]} for i, t in enumerate(lab["tasks"], 1)]}
    d["tasks"] = [{"id": "task_1", "title": title, "description": summary, "background": symptom,
                   "validation": {"type": "custom_script", "script": "check.sh",
                                  "error_message": "The ticket is not resolved yet: see the task checklist."}}]
    d["solution"] = {"summary": solution, "files_changed": [], "commands_run": [],
                     "reference_docs": (old.get("solution") or {}).get("reference_docs", "")}
    d["solution_explanation"] = f"{solution}\n\nChecked: " + "; ".join(t[1] for t in lab["tasks"]) + "."
    d["limitations"] = list(lab["limitations"])
    return d


def main() -> None:
    import django
    django.setup()
    from apps.vmware_sim.baremetal_labs import LABS
    from apps.vmware_sim import datacenter_labs as dl
    LABS._load()
    dl._load_families()
    found = {}
    for f in glob.glob(str(ROOT / "scenarios" / "*" / "*" / "scenario.yaml")):
        data = yaml.safe_load(open(f, encoding="utf-8"))
        if data.get("slug") in SPECS:
            found[data["slug"]] = (pathlib.Path(f), data)
    for slug, spec in SPECS.items():
        path, old = found[slug]
        lab = dl.LABS[slug] if spec[0] == "dc" else LABS.labs[slug]
        path.write_text(yaml.safe_dump(build(old, lab, spec), sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
        check = path.parent / "check.sh"
        registry = ("# Registry: apps.vmware_sim.datacenter_labs (datacenter_labs.validate)\n" if spec[0] == "dc"
                    else "# Registry: apps.vmware_sim.baremetal_labs (baremetal_labs.LABS.validate)\n")
        check.write_text(STUB.replace("exit 0\n", registry + "exit 0\n"), encoding="utf-8")
        check.chmod(0o755)
    print(f"wrote {len(SPECS)} labs")


if __name__ == "__main__":
    main()
