#!/usr/bin/env python3  # run with backend/.venv/bin/python
"""Write scenario.yaml + check.sh for the NetApp/Dell boot and HA labs (apps.vmware_sim.netapp_boot_labs,
dellemc_platform_labs) by cloning an existing lab of the same technology as the template. Task lists come from the registries."""
from __future__ import annotations

import copy
import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

SPECS = {
    "na-lif-revert-after-reboot": dict(
        category='High Availability & DR',
        impact='node-02 carries all client traffic, so the pair has lost its load balance and the next patch cycle would repeat the problem.',
        rules='Change only the placement and revert behaviour of svm-prod-data. Reboot node-01 only, once your change is in place.',
        tech="netapp", tpl="na-lif-port-down-migrate", difficulty="medium", minutes=20, xp=180, priority="High",
        summary="Return a LIF to its home node after a patch reboot, make it return by itself next time, and prove it with a controlled reboot.",
        tags=["fix", "netapp", "lif", "auto-revert", "reboot", "high-availability"],
        learn=["What happens to LIFs when a node reboots", "Auto-revert", "Proving a fix with a controlled reboot"],
        symptom="node-01 was rebooted for patching two hours ago. svm-prod-data is still on node-02 and node-02 carries all client traffic.",
        solution="Revert svm-prod-data to node-01:e0a, enable auto-revert on svm-prod-data (network interface modify -lif svm-prod-data -auto-revert true), then reboot node-01 and confirm the LIF returns home.",
        hints=[(10, 'Where to look: Network interfaces shows Home and Current for svm-prod-data, plus its Auto-revert setting. Compare them.'),
               (20, 'Step by step: A reboot makes the partner take over, and a LIF comes back by itself only when auto-revert is on. Send the LIF home, change that setting, then prove it with a reboot of node-01.'),
               (40, 'Full solution: network interface revert -lif svm-prod-data, then network interface modify -lif svm-prod-data -auto-revert true, then Cluster > node-01 > Reboot (system node reboot -node node-01).')],
        fail="The LIF is not home, auto-revert is off, or node-01 was not rebooted after the fix.",),
    "na-giveback-after-patch": dict(
        category='High Availability & DR',
        impact="HA is degraded: node-01 carries both nodes' load and there is no partner to take over if it fails.",
        rules='Do not reboot or take over node-01: its customers are mid-batch.',
        tech="netapp", tpl="na-lif-port-down-migrate", difficulty="medium", minutes=15, xp=150, priority="High",
        summary="Finish a planned maintenance: give node-02 back its aggregates and LIFs without rebooting node-01.",
        tags=["fix", "netapp", "ha", "giveback", "maintenance"],
        learn=["Takeover and giveback states", "Why HA is degraded while waiting", "Not disturbing the healthy node"],
        symptom="node-02 booted after patching an hour ago and waits for giveback; node-01 carries both nodes' LIFs and aggregates.",
        solution="Run storage failover giveback -ofnode node-02 (Cluster > node-02 > Giveback); do not reboot node-01; mount vol_db_data from app01 to confirm.",
        hints=[(10, "Where to look: Cluster shows each node's HA state. node-02 is waiting-for-giveback and taken over by node-01."),
               (20, 'Step by step: node-02 is already booted, so it needs a giveback, not a reboot. Afterwards check every LIF is on its home node and test a mount.'),
               (40, 'Full solution: storage failover giveback -ofnode node-02, then network interface show, then run the mount test for vol_db_data from app01.')],
        fail="node-02 is still taken over, a LIF is away from home, or node-01 was rebooted.",),
    "dellemc-idrac-post-fan-cycle": dict(
        category='Performance & Operations',
        impact='The host is running with a failed fan and an unverified boot, so it cannot be signed off for production load.',
        rules='Do not clear the iDRAC event log: it is the audit trail.',
        tech="dellemc", tpl="dellemc-idrac-fan-failure-thermal", difficulty="medium", minutes=20, xp=180, priority="Medium",
        summary="Replace the failed fan, power-cycle the server, and confirm a clean POST without clearing the event log.",
        tags=["dellemc", "idrac", "post", "reboot", "hardware"],
        learn=["Reading POST results", "Why a repair needs a boot to be verified", "Keeping the audit trail"],
        symptom="After last night's reboot esxi-01 reports POST 'complete with warnings'. The iDRAC event log says Fan2 is not spinning.",
        solution="Replace Fan2 on esxi-01 in the iDRAC fan table, then power cycle (idrac_power cycle); POST must read 'complete'. Do not clear the event log.",
        hints=[(10, 'Where to look: The iDRAC overview of esxi-01 shows boot number, POST result and uptime; the fan table shows each fan.'),
               (20, 'Step by step: A POST warning is recorded at boot time, so only a new boot re-runs POST. Repair first, then boot, and keep the event log.'),
               (40, 'Full solution: iDRAC > Fan2 > Replace, then Power cycle (idrac_power cycle) and read POST on the overview.')],
        fail="A fan is still failed, no boot happened after the repair, POST is not clean, or the event log was cleared.",),
    "dellemc-dd-filesys-disabled": dict(
        category='Data Protection',
        impact='No backups are landing on the appliance, so the recovery point is getting older every hour.',
        rules='Leave the compliance-locked archive MTree unchanged.',
        tech="dellemc", tpl="dellemc-dd-capacity-cleaning", difficulty="easy", minutes=15, xp=120, priority="High",
        summary="Enable the Data Domain filesystem left disabled after maintenance and prove backups work.",
        tags=["dellemc", "data-domain", "filesystem", "backup"],
        learn=["Filesystem state versus MTree state", "Boot epoch after enabling", "Proving with a write"],
        symptom="Since a maintenance window the backup application gets 'filesystem unavailable' on every write, although the array is healthy and has free capacity.",
        solution="Enable the filesystem (filesys enable), then write 200 GB to /data/col1/backup.",
        hints=[(10, 'Where to look: The Data Domain page shows the filesystem state above the MTrees.'),
               (20, 'Step by step: An error about a disabled filesystem is not a quota or capacity problem. Bring the filesystem back, then prove it with a backup-sized write.'),
               (40, 'Full solution: Data Domain > Enable filesystem (dd_filesys_enable), then a 200 GB write to /data/col1/backup.')],
        fail="The filesystem is still disabled, no 200 GB write succeeded, or the archive was changed.",),
}
STUB = """#!/usr/bin/env bash
# Graded lab - validation runs in-process through the {tech} engine (state-derived), not through this script.
# This stub only satisfies the scenario file contract.
exit 0
"""
LIMIT = "A training model of {what}, not vendor software: behaviour follows documentation for the part a lab needs and nothing was compared with real hardware."


def main() -> None:
    import django
    django.setup()
    from apps.vmware_sim import dellemc_platform_labs as dpl
    from apps.vmware_sim import netapp_tasks as nt
    from apps.vmware_sim.netapp_copy import OBJECTIVES as NA_OBJECTIVES
    from apps.vmware_sim.dellemc_copy import OBJECTIVES as DELL_OBJECTIVES
    for slug, sp in SPECS.items():
        tdir = ROOT / "scenarios" / sp["tech"]
        d = copy.deepcopy(yaml.safe_load((tdir / sp["tpl"] / "scenario.yaml").read_text()))
        if sp["tech"] == "netapp":
            tasks = nt.task_results({}, slug) or [{"id": t[0], "text": nt.OUTCOMES[slug][t[0]], "do": t[1]} for t in nt.TASKS[slug]]
            tasks = [{"id": t[0], "text": nt.OUTCOMES[slug][t[0]], "do": t[1]} for t in nt.TASKS[slug]]
            title = {"na-lif-revert-after-reboot": "svm-prod-data Stayed on node-02 After the Patch Reboot",
                     "na-giveback-after-patch": "node-02 Is Back From Patching but HA Is Still Degraded"}[slug]
        else:
            lab = dpl.LABS[slug]
            tasks = [{"id": t[0], "text": t[1], "do": t[2]} for t in lab["tasks"]]
            title = dpl.TITLES[slug]
        d.update(title=title, slug=slug, category=sp["category"], difficulty=sp["difficulty"], jira_priority=sp["priority"],
                 time_limit=sp["minutes"] * 60, estimated_minutes=sp["minutes"], xp_reward=sp["xp"], summary=sp["summary"], tags=sp["tags"],
                 what_you_will_learn=sp["learn"], initial_state=sp["symptom"], objectives=[t["text"] for t in tasks])
        what = "an ONTAP cluster and System Manager" if sp["tech"] == "netapp" else "Unisphere, iDRAC and Data Domain"
        outcome = (NA_OBJECTIVES if sp["tech"] == "netapp" else DELL_OBJECTIVES)[slug]
        d["description"] = (f"CONTEXT: The storage team has raised a ticket: {title}.\n\nIMPACT: {sp['impact']}\n\n"
                            f"ENVIRONMENT: FixitLab's training console for {what}; sign in with the lab credentials shown on its login card.\n\n"
                            f"SYMPTOM: {sp['symptom']}\n\nOBJECTIVE: {outcome}\n\n"
                            "TASK: Work through the checklist in order and press Check to verify against the live engine state; nothing is "
                            f"checked by a marker file. RULES: {sp['rules']} LIMITATIONS: " + LIMIT.format(what=what))
        d["hints"] = [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(sp["hints"])]
        d["guided_mode"] = {"authored": True, "enabled": True, "steps": [
            {"step": i, "task": t["id"], "command": f"# task:{t['id']}", "next_on": "task_check", "title": t["text"][:80],
             "instruction": f"{t['do']} Press Check this task when you are done; the check reads the live engine state.", "expected_output": t["text"]}
            for i, t in enumerate(tasks, 1)]}
        d["tasks"] = [{"id": "task_1", "title": title, "description": sp["summary"], "background": sp["symptom"],
                       "validation": {"type": "custom_script", "script": "check.sh", "error_message": sp["fail"]}}]
        d["solution"] = {"summary": sp["solution"], "files_changed": [], "commands_run": [sp["solution"]], "reference_docs": d.get("solution", {}).get("reference_docs", "")}
        d["limitations"] = [LIMIT.format(what=what)]
        d.pop("is_active", None)
        d.pop("retired_reason", None)
        out = tdir / slug
        out.mkdir(exist_ok=True)
        (out / "scenario.yaml").write_text(yaml.safe_dump(d, sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
        (out / "check.sh").write_text(STUB.format(tech=sp["tech"]), encoding="utf-8")
        os.chmod(out / "check.sh", 0o755)
        print("wrote", slug)


if __name__ == "__main__":
    main()
