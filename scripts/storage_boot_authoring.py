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
        tech="netapp", tpl="na-lif-port-down-migrate", difficulty="medium", minutes=20, xp=180, priority="High",
        summary="Return a LIF to its home node after a patch reboot, make it return by itself next time, and prove it with a controlled reboot.",
        tags=["fix", "netapp", "lif", "auto-revert", "reboot", "high-availability"],
        learn=["What happens to LIFs when a node reboots", "Auto-revert", "Proving a fix with a controlled reboot"],
        symptom="node-01 was rebooted for patching two hours ago. svm-prod-data is still on node-02 and node-02 carries all client traffic.",
        solution="Revert svm-prod-data to node-01:e0a, enable auto-revert on svm-prod-data (network interface modify -lif svm-prod-data -auto-revert true), then reboot node-01 and confirm the LIF returns home.",
        hints=[(0, "Network interfaces shows Home and Current for svm-prod-data: compare them."),
               (10, "A reboot makes the partner node-02 take over; the LIF comes back by itself only when its auto-revert setting is on."),
               (25, "Reverting once fixes today, not the next reboot. The LIF list has an Auto-revert column for svm-prod-data."),
               (40, "The ticket asks for proof: a reboot of node-01 after the fix, where the LIF returns without you touching it."),
               (60, "network interface revert -lif svm-prod-data, then network interface modify -lif svm-prod-data -auto-revert true, then Cluster > node-01 > Reboot (system node reboot -node node-01).")],
        fail="The LIF is not home, auto-revert is off, or node-01 was not rebooted after the fix.",
        objectives=["Compare the LIF's home and current node", "Revert it and turn auto-revert on", "Reboot node-01 and check the LIF came home"]),
    "na-giveback-after-patch": dict(
        tech="netapp", tpl="na-lif-port-down-migrate", difficulty="medium", minutes=15, xp=150, priority="High",
        summary="Finish a planned maintenance: give node-02 back its aggregates and LIFs without rebooting node-01.",
        tags=["fix", "netapp", "ha", "giveback", "maintenance"],
        learn=["Takeover and giveback states", "Why HA is degraded while waiting", "Not disturbing the healthy node"],
        symptom="node-02 booted after patching an hour ago and waits for giveback; node-01 carries both nodes' LIFs and aggregates.",
        solution="Run storage failover giveback -ofnode node-02 (Cluster > node-02 > Giveback); do not reboot node-01; mount vol_db_data from app01 to confirm.",
        hints=[(0, "Cluster shows node-02 as waiting-for-giveback, taken over by node-01."),
               (10, "The node is already booted: what it needs is a giveback, not a reboot or a takeover."),
               (25, "Rebooting node-01 would drop its customers' sessions (the ticket says they are mid-batch)."),
               (40, "Check every LIF is back on its home node after the giveback."),
               (60, "storage failover giveback -ofnode node-02, then network interface show, then run the mount test for vol_db_data from app01.")],
        fail="node-02 is still taken over, a LIF is away from home, or node-01 was rebooted.",
        objectives=["Read the HA state of both nodes", "Give node-02 back", "Check LIFs and mount vol_db_data"]),
    "dellemc-idrac-post-fan-cycle": dict(
        tech="dellemc", tpl="dellemc-idrac-fan-failure-thermal", difficulty="medium", minutes=20, xp=180, priority="Medium",
        summary="Replace the failed fan, power-cycle the server, and confirm a clean POST without clearing the event log.",
        tags=["dellemc", "idrac", "post", "reboot", "hardware"],
        learn=["Reading POST results", "Why a repair needs a boot to be verified", "Keeping the audit trail"],
        symptom="After last night's reboot esxi-01 reports POST 'complete with warnings'. The iDRAC event log says Fan2 is not spinning.",
        solution="Replace Fan2 on esxi-01 in the iDRAC fan table, then power cycle (idrac_power cycle); POST must read 'complete'. Do not clear the event log.",
        hints=[(0, "The iDRAC overview of esxi-01 shows boot number, POST result and uptime."),
               (10, "A POST warning is recorded at boot time: fixing the fan does not rewrite it."),
               (25, "Only a new boot re-runs POST. The order matters: repair first, then boot."),
               (40, "The event log is the audit trail and must stay."),
               (60, "iDRAC > Fan2 > Replace, then Power cycle (idrac_power cycle) and read POST on the overview.")],
        fail="A fan is still failed, no boot happened after the repair, POST is not clean, or the event log was cleared.",
        objectives=["Read the POST result and event log", "Replace the failed fan", "Power-cycle and confirm POST is clean"]),
    "dellemc-dd-filesys-disabled": dict(
        tech="dellemc", tpl="dellemc-dd-capacity-cleaning", difficulty="easy", minutes=15, xp=120, priority="High",
        summary="Enable the Data Domain filesystem left disabled after maintenance and prove backups work.",
        tags=["dellemc", "data-domain", "filesystem", "backup"],
        learn=["Filesystem state versus MTree state", "Boot epoch after enabling", "Proving with a write"],
        symptom="Since a maintenance window the backup application gets 'filesystem unavailable' on every write; capacity is fine.",
        solution="Enable the filesystem (filesys enable), then write 200 GB to /data/col1/backup.",
        hints=[(0, "The Data Domain page shows the filesystem state above the MTrees."),
               (10, "A write error that mentions a disabled filesystem is not a quota or capacity problem."),
               (25, "Enabling starts a new filesystem boot: caches are cold and sessions reconnect."),
               (40, "Leave the compliance-locked archive MTree alone."),
               (60, "Data Domain > Enable filesystem (dd_filesys_enable), then a 200 GB write to /data/col1/backup.")],
        fail="The filesystem is still disabled, no 200 GB write succeeded, or the archive was changed.",
        objectives=["Read the filesystem state", "Enable the filesystem", "Write 200 GB to the backup MTree"]),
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
        d.update(title=title, slug=slug, difficulty=sp["difficulty"], jira_priority=sp["priority"], time_limit=sp["minutes"] * 60,
                 estimated_minutes=sp["minutes"], xp_reward=sp["xp"], summary=sp["summary"], tags=sp["tags"], what_you_will_learn=sp["learn"],
                 initial_state=sp["symptom"], objectives=sp["objectives"])
        what = "an ONTAP cluster and System Manager" if sp["tech"] == "netapp" else "Unisphere, iDRAC and Data Domain"
        d["description"] = (f"CONTEXT: The storage team has raised a ticket: {title}.\n\nENVIRONMENT: FixitLab's training console for {what}; sign in with the lab credentials shown on its login card.\n\nSYMPTOM: {sp['symptom']}\n\nOBJECTIVE: {sp['summary']}\n\n"
                            "HOW IT IS GRADED: every task in the checklist must be true on the live engine state and the lab's constraints must hold; nothing is "
                            "checked by a marker file.\n\nLIMITATIONS: " + LIMIT.format(what=what))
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
