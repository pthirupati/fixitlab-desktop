#!/usr/bin/env python3  # run with backend/.venv/bin/python
"""Write scenario.yaml + check.sh for the cross-technology labs (backend/apps/labs/crosstech_labs.py). Idempotent.

Titles, tickets, tasks and limitations come from the registries, so the text cannot describe a check the grader does not run.
"""
from __future__ import annotations

import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

STUB = """#!/usr/bin/env bash
# Graded in-process across both tools (backend/apps/labs/crosstech.py): every side's tasks true and no collateral damage.
# This stub only satisfies the scenario file contract.
exit 0
"""
COSTS = (0, 10, 25, 40, 60)
TOOL = {"linux": "the lab terminal (the server named in the ticket)", "vmware": "the vSphere console (Open VMware)",
        "datacenter": "the Data Center Floor (BMC user root, password calvin)", "baremetal": "the MAAS / LXD console",
        "terraform": "the Terraform workspace", "k8s": "kubectl in the Kubernetes lab"}

# slug: (technology, simulation_type, consoles, extra yaml flags, difficulty, [hint1, hint2, hint3], solution)
SPECS = {
    "xt-rightsize-orders-api": ("vmware", "rhel", ["terminal", "vmware"], {"vmware_link": True, "cross_technology": True}, "medium",
        ["Two things are wrong and they live in different tools: the machine's size and the application's setting.",
         "vSphere will not change CPU or memory on a powered-on VM. A heap larger than the machine can never start.",
         "Read /etc/sysconfig/orders-api, then `systemctl status orders-api`."],
        "vSphere: power off api-prod-01, set 4 vCPU / 8192 MB, power on. Terminal: set HEAP_MB=6144 in "
        "/etc/sysconfig/orders-api; systemctl enable --now orders-api."),
    "xt-db-snapshot-and-hardening": ("vmware", "rhel", ["terminal", "vmware"], {"vmware_link": True, "cross_technology": True}, "easy",
        ["Do the hypervisor part first: the snapshot is your way back from the guest change.",
         "Snapshot Manager lists what exists. The new one needs exactly the name in the ticket.",
         "sshd applies the first PermitRootLogin line it reads; `ls -l` shows who can read the secrets file."],
        "vSphere: delete pre-upgrade-2024-01, take snapshot pre-hardening. Terminal: sed -i 's/^PermitRootLogin yes/"
        "PermitRootLogin no/' /etc/ssh/sshd_config; chmod 600 /etc/orders/db.env."),
    "xt-backup-network-rsync": ("vmware", "rhel", ["terminal", "vmware"], {"vmware_link": True, "cross_technology": True}, "medium",
        ["A new network needs a port group before any VM can use it.",
         "Create the port group with the exact name and VLAN id, then edit the VM's network adapter.",
         "In the guest, a runtime firewall rule is lost on reload and a permanent rule is not active until reload."],
        "vSphere: new port group Backup-VLAN-150 (VLAN 150); connect api-prod-01's adapter to it. Terminal: firewall-cmd "
        "--permanent --add-port=873/tcp; firewall-cmd --reload; systemctl enable --now rsyncd."),
    "xt-esxi-evacuate-psu": ("datacenter", "datacenter", ["datacenter", "vmware"], {"vmware_link": True, "datacenter_link": True}, "medium",
        ["A host is emptied before anyone touches its hardware.",
         "vMotion moves running machines; powering them off would be an outage.",
         "Maintenance mode comes after the host is empty. The failed supply is on the server at R05-U10."],
        "vSphere: migrate every VM from esxi-02 to esxi-01, enter maintenance mode. Datacenter floor: hot-swap PSU1 of esxi-02."),
    "xt-db-array-and-backup-job": ("datacenter", "rhel", ["terminal", "datacenter"], {"datacenter_link": True}, "medium",
        ["The array is repaired on the floor; the backup is repaired on the server.",
         "A degraded RAID 5 needs a replacement drive before a rebuild can start.",
         "A commented cron line never runs, and cron cannot execute a script without the execute bit."],
        "Floor: assign PD5 as hot spare, rebuild VD1, wait until optimal. Terminal: chmod 755 /usr/local/bin/backup.sh; "
        "sed -i 's/^#30 1/30 1/' /etc/cron.d/nightly-backup."),
    "xt-web-cable-and-https": ("datacenter", "rhel", ["terminal", "datacenter"], {"datacenter_link": True}, "easy",
        ["Start at layer 1: is every cable seated?",
         "A reachable host can still refuse HTTPS: check the service and the firewall.",
         "Open the rear view of esxi-01; then `systemctl status nginx` and `firewall-cmd --list-all`."],
        "Floor: plug NIC1-rear. Terminal: systemctl enable --now nginx; firewall-cmd --permanent --add-service=https; "
        "firewall-cmd --reload."),
    "xt-gpu-fan-and-powercap": ("datacenter", "rhel", ["terminal", "datacenter"], {"datacenter_link": True}, "easy",
        ["Fix the cause before removing the workaround.",
         "The floor shows which fan of gpu-node-01 is failed.",
         "`systemctl list-units` shows what is capping the node and what is not running."],
        "Floor: replace the failed fan of gpu-node-01. Terminal: systemctl disable --now gpu-powercap; systemctl enable --now "
        "training."),
    "xt-switch-vlan-and-gateway": ("networking", "rhel", ["terminal", "datacenter"], {"datacenter_link": True}, "hard",
        ["There are two faults on one path: the switch port and the server's own settings.",
         "`show interfaces` on sw-core-01 gives the port's VLAN; `ip route` and `cat /etc/resolv.conf` give the server's view.",
         "An nmcli change is only applied when the connection is brought up again."],
        "sw-core-01: interface Ethernet1, switchport access vlan 10. Terminal: nmcli con mod eth0 ipv4.gateway 10.20.0.1 "
        "ipv4.dns 10.20.0.53; nmcli con up eth0."),
    "xt-maas-deploy-ansible-inventory": ("ansible", "rhel", ["terminal", "baremetal"], {}, "medium",
        ["A node is provisioned first and only then handed to configuration management.",
         "MAAS needs the node commissioned before it can deploy it.",
         "Keep the [web] group as it is; only the [gpu] group changes."],
        "MAAS: commission gpu-node-07, deploy ubuntu/jammy. Terminal: replace 10.10.20.55 with 10.10.20.11 in the [gpu] group "
        "of /etc/ansible/hosts."),
    "xt-lxd-backend-and-proxy": ("networking", "rhel", ["terminal", "lxd", "baremetal"], {}, "medium",
        ["A 502 means the proxy is fine to talk to but its backend is not.",
         "An instance has an address only while it runs.",
         "Compare the address on the batch-job page with the upstream in /etc/nginx/conf.d/api.conf."],
        "LXD: start batch-job. Terminal: set `server 10.10.2.6:8000;` in /etc/nginx/conf.d/api.conf; systemctl enable --now nginx."),
    "xt-terraform-bucket-k8s-backup": ("kubernetes", "kubernetes", ["k8s", "terraform"], {}, "medium",
        ["The cluster workload depends on something that does not exist yet.",
         "Create the bucket in code with the resource name from the ticket, then apply.",
         "`kubectl get cm backup-config -n shop -o yaml` and `kubectl get deploy -n shop`."],
        "Terraform: add resource aws_s3_bucket.backups (bucket acme-orders-backups-prod), apply. kubectl patch configmap "
        "backup-config -n shop --type=merge -p '{\"data\":{\"BUCKET\":\"acme-orders-backups-prod\"}}'; kubectl scale deployment "
        "backup-agent -n shop --replicas=2."),
    "xt-api-port-terraform-and-host": ("terraform", "rhel", ["terraform", "terminal"], {}, "medium",
        ["Traffic has to pass two filters: the cloud security group and the host firewall.",
         "Change the code and apply; the check reads the applied group, not only the file.",
         "Each ingress block is one rule: replace the public SSH rule with the API rule, or delete it and add one."],
        "Terraform: in aws_security_group.api replace the 0.0.0.0/0 SSH rule with 8443/tcp from 10.0.0.0/8, apply. Terminal: "
        "firewall-cmd --permanent --add-port=8443/tcp; firewall-cmd --reload; systemctl enable --now orders-api."),
    "xt-hw-gpu-xid79-node": ("kubernetes", "kubernetes", ["k8s", "datacenter"], {"datacenter_link": True}, "hard",
        ["The node and the server are one machine: what kubectl shows is caused by hardware on the floor.",
         "`kubectl describe node gpu-worker-1` and `ssh gpu-worker-1 dmesg` name the fault and the GPU.",
         "The floor refuses the replacement until the node is drained and a change naming gpu-node-01 is in implementation."],
        "kubectl drain gpu-worker-1 --ignore-daemonsets --delete-emptydir-data. Floor change calendar: create a change "
        "'Replace GPU in gpu-node-01', submit, approve, implement. Floor: replace the GPU of gpu-node-01. ssh gpu-worker-1 "
        "nvidia-smi --gpu-reset -i 3. kubectl uncordon gpu-worker-1."),
    "xt-hw-amd-gpu-overheat": ("kubernetes", "kubernetes", ["k8s", "datacenter"], {"datacenter_link": True}, "hard",
        ["A hot card is a symptom: look for what stopped cooling it.",
         "`ssh gpu-worker-1 amd-smi metric` shows the temperature; `ssh gpu-worker-1 ipmitool sensor` shows the fan.",
         "Drain first, then an approved change naming gpu-node-01, then the fan, then a GPU reset."],
        "kubectl drain gpu-worker-1 --ignore-daemonsets --delete-emptydir-data. Floor change calendar: create a change "
        "'Replace fan in gpu-node-01', submit, approve, implement. Floor: replace the fan of gpu-node-01. ssh gpu-worker-1 "
        "amd-smi reset --gpureset -g 2. kubectl uncordon gpu-worker-1."),
    "xt-hw-esxi-dimm": ("datacenter", "datacenter", ["datacenter", "vmware"], {"vmware_link": True, "datacenter_link": True},
        "medium",
        ["A host is emptied before anyone touches its hardware.",
         "vCenter shows the hardware sensor alarm; the floor's server console (esxcli hardware memory get) names the DIMM.",
         "The floor refuses the DIMM until no VM runs on esxi-01, it is in maintenance mode and a change naming it is in "
         "implementation."],
        "vSphere: vMotion every VM from esxi-01 to esxi-02, enter maintenance mode. Floor change calendar: create a change "
        "'Replace DIMM in esxi-01', submit, approve, implement. Floor: replace the DIMM of esxi-01 and power cycle it from "
        "the BMC. vSphere: exit maintenance mode."),
}


def tasks_of(lab) -> list[tuple[str, str, str]]:
    from apps.vmware_sim import datacenter_labs as dl
    from apps.vmware_sim import terraform_labs as tl
    from apps.vmware_sim import vmware_labs as vl
    from apps.vmware_sim.baremetal_labs import LABS as BM
    from apps.vmware_sim.k8s_labs import LABS as K8S
    sides = {"vmware": vl.CROSS, "datacenter": dl.CROSS, "baremetal": BM.cross, "terraform": tl.LABS.cross, "k8s": K8S.cross}
    out = [(f"{kind}:{t[0]}", t[1], t[2]) for kind in lab.consoles for t in sides[kind][lab.slug]["tasks"]]
    if lab.host:
        out += [(f"linux:{t[0]}", t[1], t[2]) for t in lab.host.tasks]
    return out


def build(lab, spec) -> dict:
    tech, sim_type, consoles, flags, difficulty, hints, solution = spec
    sides = list(lab.consoles) + (["linux"] if lab.host else [])
    tasks = tasks_of(lab)
    tools = " and ".join(TOOL[s] for s in sides)
    minutes, xp = {"easy": (20, 120), "medium": (30, 180), "hard": (40, 250)}[difficulty]
    summary = "; ".join(t[1] for t in tasks) + "."
    walk = [*hints, f"You need {tools}. Neither tool alone passes the check.", solution]
    data = {
        "title": lab.title, "slug": lab.slug, "technology": tech, "category": "Fix", "difficulty": difficulty,
        "scenario_type": "fix", "lab_mode": "simulation", "simulation_type": sim_type, "time_limit": minutes * 60,
        "estimated_minutes": minutes, "max_score": 100, "xp_reward": xp, "is_free": False, "infrastructure_type": "simulation",
        "jira_priority": "High" if difficulty == "hard" else "Medium", "graded_family": "crosstech",
        "tags": ["cross-technology", *[s for s in sides if s != "linux"]], "summary": summary,
        "what_you_will_learn": ["Follow one fault across two tools", "Prove each half from that tool's own state"],
        "description": (
            f"TICKET: {lab.ticket}\n\nTOOLS: {tools}.\n\nHOW IT IS GRADED: every task in the checklist must be true in both "
            "tools, and nothing outside the ticket may be disturbed. No marker file is read.\n\nLIMITATIONS: "
            + " ".join(lab.limitations)),
        "initial_state": lab.ticket, "objectives": [t[1] for t in tasks],
        "hints": [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(zip(COSTS, walk))],
        "consoles": consoles, **flags,
        "guided_mode": {"authored": True, "enabled": True, "steps": [
            {"step": i, "task": tid, "command": f"# task:{tid}", "next_on": "task_check", "title": text[:80],
             "instruction": f"{do} Press Check this task when you are done.", "expected_output": text}
            for i, (tid, text, do) in enumerate(tasks, 1)]},
        "tasks": [{"id": "task_1", "title": lab.title, "description": summary, "background": lab.ticket,
                   "validation": {"type": "custom_script", "script": "check.sh",
                                  "error_message": "The ticket is not resolved yet: see the task checklist."}}],
        "solution": {"summary": solution, "files_changed": [], "commands_run": [], "reference_docs": ""},
        "solution_explanation": f"{solution}\n\nChecked: {summary}",
        "limitations": list(lab.limitations),
    }
    return data


CONSOLE_TOOL = {
    "linux": "the lab terminal (the server named in the ticket)", "vmware": "the vSphere console (Open VMware)",
    "datacenter": "the Data Center Floor (BMC user root, password calvin)", "baremetal": "the MAAS console",
    "terraform": "the Terraform workspace", "k8s": "kubectl in the lab terminal or the Kubernetes console",
    "aws": "the AWS console", "awx": "the AWX console", "cicd": "the CI/CD console (repository and pipeline runs)",
    "monitoring": "the Prometheus / Alertmanager console",
}


def build_combo(lab, combo, blocks) -> dict:
    """Scenario data for a composed lab: every text comes from the fault blocks the grader runs."""
    sides = list(lab.consoles) + (["linux"] if lab.host else [])
    order = [(n, blk) for side in sides for n, blk in enumerate(blocks, 1) if blk.side == side]
    tasks = [(f"{blk.side}:b{n}-{t[0]}", t[1], t[2], blk) for n, blk in order for t in blk.tasks]
    tools = "; ".join(CONSOLE_TOOL[s] for s in sides)
    minutes, xp = {"easy": (20, 120), "medium": (30, 180), "hard": (45, 260)}[combo.difficulty]
    names = [CONSOLE_TOOL[s] for s in sides]
    summary = f"{combo.title}: " + "; ".join(t[1] for t in tasks) + "."
    half = (len(blocks) + 1) // 2

    def numbered(attr, start=0, stop=None):
        return " ".join(f"({i}) {getattr(blk, attr)}" for i, blk in enumerate(blocks[start:stop], start + 1))

    expected = "\n".join(f"({i}) {blk.verify[0]} -> {blk.verify[1]}" for i, blk in enumerate(blocks, 1))
    solution = "\n".join(f"({i}) {blk.solve}" for i, blk in enumerate(blocks, 1))
    walk = [
        f"There are {len(blocks)} separate faults, spread over {' and '.join(names)}. Look before changing anything. " + numbered("look"),
        "What is wrong: " + numbered("cause", 0, half),
        "What is wrong, continued: " + numbered("cause", half),
        "How to repair each one: " + numbered("how"),
        f"Exact fix:\n{solution}\nExpected afterwards:\n{expected}",
    ]
    flags = {}
    if "vmware" in sides:
        flags["vmware_link"] = True
    if "datacenter" in sides:
        flags["datacenter_link"] = True
    return {
        "title": lab.title, "slug": lab.slug, "technology": combo.tech, "category": "Fix", "difficulty": combo.difficulty,
        "scenario_type": "fix", "lab_mode": "simulation", "simulation_type": "kubernetes" if "k8s" in sides else "rhel",
        "time_limit": minutes * 60, "estimated_minutes": minutes, "max_score": 100, "xp_reward": xp, "is_free": False,
        "infrastructure_type": "simulation", "jira_priority": "High" if combo.difficulty == "hard" else "Medium",
        "graded_family": "crosstech", "tags": ["cross-technology", *[s for s in sides if s != "linux"]], "summary": summary,
        "what_you_will_learn": [blk.how for blk in blocks],
        "description": (
            f"TICKET: {lab.ticket}\n\nTOOLS: {tools}.\n\nHOW IT IS GRADED: every task in the checklist must be true in "
            "every tool named above, and nothing outside the ticket may be disturbed. Solving only one side does not pass. "
            "No marker file is read.\n\nLIMITATIONS: " + " ".join(lab.limitations)),
        "initial_state": " ".join(f"({i}) {blk.ticket}" for i, blk in enumerate(blocks, 1)),
        "objectives": [t[1] for t in tasks],
        "hints": [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(zip(COSTS, walk))],
        "consoles": [*lab.consoles, "terminal"], **flags,
        "guided_mode": {"authored": True, "enabled": True, "steps": [
            {"step": i, "task": tid, "command": f"# task:{tid}", "next_on": "task_check", "title": text[:80],
             "instruction": f"{do} Press Check this task when you are done.",
             "expected_output": f"{blk.verify[0]} -> {blk.verify[1]}"}
            for i, (tid, text, do, blk) in enumerate(tasks, 1)]},
        "tasks": [{"id": "task_1", "title": lab.title, "description": summary, "background": lab.ticket,
                   "validation": {"type": "custom_script", "script": "check.sh",
                                  "error_message": "The ticket is not resolved yet: see the task checklist."}}],
        "solution": {"summary": solution, "files_changed": [], "commands_run": [blk.solve for blk in blocks], "reference_docs": ""},
        "solution_explanation": f"Root causes:\n{numbered('cause')}\n\nFix:\n{solution}\n\nExpected output:\n{expected}",
        "limitations": list(lab.limitations),
    }


def write(technology: str, slug: str, data: dict) -> None:
    path = ROOT / "scenarios" / technology / slug
    path.mkdir(parents=True, exist_ok=True)
    (path / "scenario.yaml").write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
    (path / "check.sh").write_text(STUB, encoding="utf-8")
    (path / "check.sh").chmod(0o755)


def main() -> None:
    import django
    django.setup()
    from apps.labs import crosstech, crosstech_combos
    missing = set(crosstech.LABS) ^ (set(SPECS) | set(crosstech_combos.COMBOS))
    if missing:
        raise SystemExit(f"specs and registry differ: {sorted(missing)}")
    for slug, spec in SPECS.items():
        write(spec[0], slug, build(crosstech.LABS[slug], spec))
    for slug, combo in crosstech_combos.COMBOS.items():
        write(combo.tech, slug, build_combo(crosstech.LABS[slug], combo, crosstech_combos.BLOCKS[slug]))
    print(f"wrote {len(SPECS) + len(crosstech_combos.COMBOS)} labs")


if __name__ == "__main__":
    main()
