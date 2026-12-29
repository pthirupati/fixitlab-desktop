"""End-to-end projects across technologies: one environment, every stage checked on what the technologies now hold.

Each project runs in a single session (see lesson_consoles_projects.py), so the failure and recovery stages are caused
by the platform and observed elsewhere, not scripted: a failed floor server takes its cluster node and scrape target
down, a full datastore refuses a backup, an enabled persistence unit comes back after a reboot.
"""
from __future__ import annotations

import json

from apps.labs.provisioner.simulation import company_env, lw_net
from apps.labs.provisioner.simulation.linux_labs import add_unit, mkdir, mkfile, start_unit

from .base import Lesson, quiz, run, task
from .util import service_is, text_of

API = "api-prod-01.fixitlab.local"
WEB = "web-prod-01.fixitlab.local"
_PROM = "/etc/prometheus/prometheus.yml"


def _all(*checks):
    """Every (predicate, what is missing) pair holds; the first that does not is the answer."""
    def check(env):
        for test, why in checks:
            try:
                ok = bool(test(env))
            except (KeyError, IndexError, TypeError, AttributeError, StopIteration, ValueError):
                ok = False
            if not ok:
                return False, why
        return True, ""
    return check


def _says(path: str, *words: str):
    def test(env):
        text = (text_of(env, path) or "").lower()
        return all(w.lower() in text for w in words)
    return test


def _vm(env, name: str) -> dict:
    return env.consoles["p-vsphere"].vm(name)


def _on(name: str):
    return lambda env: _vm(env, name).get("power") == "poweredOn"


def _off(name: str):
    return lambda env: bool(_vm(env, name)) and _vm(env, name).get("power") != "poweredOn"


def _snapshot(name: str, label: str):
    return lambda env: any(s["name"] == label for s in _vm(env, name).get("snapshots") or [])


def _target(instance: str, health: str):
    return lambda env: env.consoles["p-monitoring"].targets().get(instance) == health


def _approved(*actions: str):
    return lambda env: set(actions) <= env.consoles["p-change"].approved()


def _closed(env):
    return any(r["stage"] == "closed" for r in env.consoles["p-change"].records)


def _new_boot(env):
    first = env.state.__dict__.get("_first_boot_time")
    return first is not None and env.state.boot_time > first


def _points(env, client: str) -> list:
    return [p for p in env.consoles["p-commvault"].points(client) if p.get("vm_spec")]


def _names_point(path: str, client: str):
    def test(env):
        text = text_of(env, path) or ""
        return any(p["id"] in text for p in _points(env, client))
    return test


def _in_group(client: str):
    return lambda env: client in env.consoles["p-commvault"].data()["vsa"]["content"]


def _raise(actions: str, justification: str, plan: str, backout: str) -> str:
    return (f"chg raise actions={actions} justification='{justification}' plan='{plan}' backout='{backout}' "
            "verify='check the service answers and monitoring is green' impact='the shop service'")


def _add_target(instance: str) -> list[str]:
    return [f"sed -i \"s/'node-3:9100'/'node-3:9100', '{instance}'/\" {_PROM}", "prom reload", "prom targets"]


# =========================================================================== 1: a web platform on vSphere
_WEB_REQ = """Requirements: the shop web platform
- runs on api-prod-01 (vSphere); content lives on its own 20 GB disk mounted at /srv/shop, also after a reboot
- nginx serves it, starts at boot, HTTP open in the firewall permanently
- monitored by Prometheus as api-prod-01:9100
- no direct root login over SSH
- a tested failure drill, a Commvault VM backup and a snapshot before every upgrade
- power-off, reset, revert and delete need an approved change
"""


def _web_setup(env):
    mkfile(env.state, "/root/REQUIREMENTS.md", _WEB_REQ)
    lw_net.fw(env.state)


def _disk_seen(env):
    disk = env.state.block_devices.get("/dev/sdc")
    return disk is not None and disk.present


def _mounted(env):
    return "/srv/shop" in json.dumps(env.state.mounts, default=str)


def _fstab(env):
    return "/srv/shop" in (text_of(env, "/etc/fstab") or "")


def _http_open(env):
    f = lw_net.fw(env.state)
    return all("http" in f[side]["public"]["services"] for side in ("run", "perm"))


def _root_login_off(env):
    return "PermitRootLogin no" in (text_of(env, "/etc/ssh/sshd_config.d/10-hardening.conf") or "")


def _version(want: str):
    return lambda env: (text_of(env, "/srv/shop/version.txt") or "").strip() == want


def _reverted(env):
    return int(_vm(env, "api-prod-01").get("reverts") or 0) >= 1


WEB_PLATFORM = Lesson(
    slug="project-web-platform-vsphere", tech="Projects", title="Capstone: a web platform from requirements to handover",
    level="production", minutes=90,
    summary="vSphere, Linux, storage, monitoring, change control, backup, security and an upgrade with rollback, "
            "in one environment.",
    simple="Build a service the way a team runs it: agree it, build it, watch it, break it on purpose, protect it, "
           "change it and hand it over.",
    analogy="Opening a shop: the lease, the shelves, the alarm, the fire drill, the insurance and the keys.",
    why="Each tool alone is easy. The work is in the order, and in proving each stage before the next.",
    words=(("change request", "permission to do something that can break a service"), ("failure drill", "breaking it on purpose"),
           ("recovery point", "a backup you can restore from"), ("rollback", "the way back")),
    diagram="flowchart LR\n  req --> vc[\"vSphere disk\"] --> os[\"Linux storage and nginx\"] --> mon[\"Prometheus\"] --> chg[\"change\"] --> drill[\"power-off drill\"] --> bk[\"Commvault\"] --> sec[\"hardening\"] --> up[\"upgrade and rollback\"] --> close[\"handover\"]",
    parts=(("vSphere", "the machine, its disks and snapshots", "no capacity and no way back"),
           ("Prometheus", "says whether it is up", "users report the outage first"),
           ("Commvault", "keeps a copy outside the machine", "a lost VM is lost data"),
           ("change control", "stops unplanned disruption", "anyone can power off production")),
    failures=(("A console refuses an action", "chg list", "raise and start a change that covers it"),
              ("Backup refused", "read the reason; vc datastore list", "free or add datastore space"),
              ("An upgrade misbehaves", "compare with the requirement", "revert the snapshot taken before it")),
    real_world="Simulated: the hypervisor, monitoring and backup are models that share one environment. The order of work "
               "and the reasons for it are the ones a real delivery uses.",
    setup=_web_setup, hostname="api-prod-01",
    consoles=(("p-commvault", "cv-vmware-project-protect-drill"), ("p-vsphere", "cv-vmware-project-protect-drill"),
              ("p-monitoring", "prom-alert-never-fires"), ("p-change", "")),
    steps=(
        run("requirements", "Stage 1: requirements", "Read what was asked for.", ["cat /root/REQUIREMENTS.md"],
            [r"cat\s+\S*REQUIREMENTS"], how="Each line becomes a check later."),
        task("architecture", "Stage 2: architecture",
             "Find where the VM lives and record the design in /root/DESIGN.txt: server=, datastore= and mount=.",
             _all((_says("/root/DESIGN.txt", "server=api-prod-01", "datastore=datastore-ssd-01", "mount=/srv/shop"),
                   "/root/DESIGN.txt needs server=, the VM's real datastore= and mount=.")),
             ["vc vm show api-prod-01", "echo server=api-prod-01 > /root/DESIGN.txt",
              "echo datastore=datastore-ssd-01 >> /root/DESIGN.txt", "echo mount=/srv/shop >> /root/DESIGN.txt"],
             ["vc vm show api-prod-01 names the datastore."]),
        task("provision", "Stage 3: hardware", "Add a 20 GB disk in vSphere and make the guest see it.",
             _all((_disk_seen, "The guest does not see a new disk yet. Rescan the SCSI bus after adding it.")),
             ["vc vm add-disk api-prod-01 20", "echo \"- - -\" > /sys/class/scsi_host/host0/scan", "lsblk"],
             ["vc vm add-disk NAME SIZE_GB", "A hot-added disk appears after a rescan of /sys/class/scsi_host/host0/scan."]),
        task("storage", "Stage 4: storage", "Put XFS on the new disk and mount it at /srv/shop, now and at boot.",
             _all((_mounted, "/srv/shop is not mounted."), (_fstab, "/etc/fstab has no entry for /srv/shop.")),
             ["mkfs.xfs /dev/sdc", "mkdir -p /srv/shop", "mount /dev/sdc /srv/shop",
              "echo '/dev/sdc /srv/shop xfs defaults 0 0' >> /etc/fstab"], ["mkfs.xfs, mount, then /etc/fstab."]),
        task("deploy", "Stage 5: deploy", "Install nginx, start it at boot and publish version 'shop v1' in /srv/shop/version.txt.",
             _all((lambda e: service_is(e, "nginx", active="active", enabled="enabled"), "nginx is not active and enabled."),
                  (_version("shop v1"), "/srv/shop/version.txt should say: shop v1"), (_mounted, "Mount the data disk first.")),
             ["dnf install -y nginx", "systemctl enable --now nginx", "echo 'shop v1' > /srv/shop/version.txt"],
             ["dnf install, then systemctl enable --now."]),
        task("network", "Stage 6: network", "Open HTTP in the firewall now and permanently.",
             _all((_http_open, "The http service must be open now and permanently.")),
             ["firewall-cmd --permanent --add-service=http", "firewall-cmd --reload"], ["Permanent rule, then reload."]),
        task("monitoring", "Stage 7: monitoring", "Add api-prod-01:9100 to the node job, reload and check the target.",
             _all((_target("api-prod-01:9100", "up"), "Prometheus has no api-prod-01:9100 target that is up.")),
             _add_target("api-prod-01:9100"), [f"Edit {_PROM}, then prom reload."]),
        run("gate", "Stage 8: change control", "Try the failure drill without permission.", ["vc vm poweroff api-prod-01"],
            [r"vc\s+vm\s+poweroff\s+api-prod-01"], ok_codes=(1,), how="Refused: a disruptive action needs a change."),
        task("rejected", "Stage 9: a change the CAB refuses", "Raise a change with no backout plan and read why it is refused.",
             _all((lambda e: any(r["stage"] == "rejected" for r in e.consoles["p-change"].records), "No change has been refused yet."),
                  ),
             ["chg raise actions=poweroff justification='drill' plan='power off' || true"],
             ["chg raise actions=poweroff justification='...' plan='...' and nothing else."]),
        task("approved", "Stage 10: an approved change",
             "Raise a complete change for poweroff, reset, rollback and delete, then start it.",
             _all((_approved("poweroff", "reboot", "rollback", "delete"), "No change in implementation covers poweroff, reboot, rollback and delete.")),
             [_raise("poweroff,reboot,rollback,delete", "Failure drill and first upgrade of the shop platform",
                     "power off and reboot for the drill, roll back by snapshot revert, delete old snapshots",
                     "power the VM on again and revert the pre-upgrade snapshot"), "chg start CHG0002"],
             ["Justification, plan naming every action, backout, verification and impact.", "chg list, then chg start NUMBER."]),
        task("drill", "Stage 11: failure drill", "Power the VM off and see what monitoring reports.",
             _all((_off("api-prod-01"), "The VM is still powered on."), (_target("api-prod-01:9100", "down"), "Monitoring does not show the target down.")),
             ["vc vm poweroff api-prod-01", "prom targets"], ["vc vm poweroff, then prom targets."]),
        task("recover", "Stage 12: recover", "Power it on and prove the service came back by itself.",
             _all((_on("api-prod-01"), "The VM is off."), (_new_boot, "The guest has not booted again. Run a command in it after power on."),
                  (_target("api-prod-01:9100", "up"), "Monitoring does not show the target up."),
                  (lambda e: service_is(e, "nginx", active="active"), "nginx did not come back.")),
             ["vc vm poweron api-prod-01", "systemctl is-active nginx", "prom targets"], ["Power on, then check inside the guest."]),
        task("group", "Stage 13: backup scope", "Put the VM in the Commvault VM group.",
             _all((_in_group(API), "api-prod-01 is not in the VMware-Prod VM group.")),
             [f"cv add-vm {API}"], ["cv add-vm CLIENT"]),
        run("refused", "Stage 14: a backup that fails", "Run a full backup and read why it is refused.",
            [f"cv backup {API} Full"], [r"cv\s+backup\s+api-prod-01"], ok_codes=(1,),
            how="The datastore has no room for the backup's snapshot: a storage problem seen from the backup tool."),
        task("backup", "Stage 15: fix capacity and protect", "Give the datastore room, then complete the backup.",
             _all((lambda e: _points(e, API), "There is no VM recovery point for api-prod-01 yet.")),
             ["vc datastore expand datastore-ssd-01 500", f"cv backup {API} Full", f"cv points {API}"],
             ["vc datastore expand NAME GB"]),
        task("security", "Stage 16: security assessment", "Forbid direct root login in /etc/ssh/sshd_config.d/10-hardening.conf.",
             _all((_root_login_off, "10-hardening.conf does not set PermitRootLogin no."),
                  (lambda e: service_is(e, "sshd", active="active"), "sshd is not running.")),
             ["echo 'PermitRootLogin no' > /etc/ssh/sshd_config.d/10-hardening.conf", "systemctl reload sshd"],
             ["One drop-in line, then reload sshd."]),
        task("rollback", "Stage 17: a failed upgrade",
             "Snapshot as pre-upgrade, publish 'shop v2-broken', then roll the VM back and confirm version 1 returned.",
             _all((_snapshot("api-prod-01", "pre-upgrade"), "Take the snapshot pre-upgrade first."),
                  (_reverted, "The VM has not been reverted."), (_version("shop v1"), "The content is not back at shop v1.")),
             ["vc vm snapshot api-prod-01 pre-upgrade", "echo 'shop v2-broken' > /srv/shop/version.txt",
              "vc vm revert api-prod-01 pre-upgrade", "cat /srv/shop/version.txt"],
             ["vc vm snapshot NAME LABEL", "vc vm revert NAME LABEL, then read the file in the guest."]),
        task("upgrade", "Stage 18: upgrade", "Publish the good release 'shop v2'.",
             _all((_reverted, "Rehearse the rollback first."), (_version("shop v2"), "version.txt should say: shop v2"),
                  (lambda e: service_is(e, "nginx", active="active"), "nginx is not running.")),
             ["echo 'shop v2' > /srv/shop/version.txt", "systemctl reload nginx"], ["Write the new version and reload."]),
        run("performance", "Stage 19: performance", "Check load, memory and the data disk after the change.",
            ["uptime", "free -h", "df -h /srv/shop"], [r"uptime", r"free", r"df\s"], how="A change ends when the host looks healthy."),
        task("closure", "Stage 20: documentation and closure",
             "Close the change and write /root/HANDOVER.txt: server, datastore, the snapshot label and the recovery point id.",
             _all((_closed, "The change is still open."),
                  (_says("/root/HANDOVER.txt", "api-prod-01", "datastore-ssd-01", "pre-upgrade"), "HANDOVER.txt is missing the server, datastore or rollback snapshot."),
                  (_names_point("/root/HANDOVER.txt", API), "HANDOVER.txt does not name a real recovery point (cv points).")),
             ["chg close CHG0002 'drill, backup and upgrade verified in monitoring'",
              "echo 'api-prod-01 on datastore-ssd-01, rollback snapshot pre-upgrade' > /root/HANDOVER.txt",
              "echo 'recovery point rp-1002' >> /root/HANDOVER.txt"],
             ["cv points api-prod-01.fixitlab.local lists the ids."]),
        quiz("why", "Why in this order?", "Why was the backup taken before the upgrade, when a snapshot was also taken?",
             ["It was not needed", "A snapshot lives with the VM and its datastore; a backup survives losing them",
              "Snapshots cannot be reverted", "Backups are faster to take"], 1,
             "A snapshot is a quick way back for a change. It is not a copy that survives the loss of the storage."),
    ),
)


# =========================================================================== 2: AI inference on GPU infrastructure
_AI_REQ = """Requirements: internal LLM service
- model large-llm-70b, int8 or better, context 4096, batch 8, served on http://llm:8000
- runs on the GPU nodes; each model replica may use at most 2 GPUs
- the GPU server gpu-node-01 is monitored as gpu-node-01:9100
- a bad release must be rolled back; a server failure must be visible and recovered
- the pod gets no Kubernetes API token; two replicas at the end
- changes to the workload need an approved change
"""


def _ai_setup(env):
    mkfile(env.state, "/root/REQUIREMENTS.md", _AI_REQ)


def _kube(env, command: str) -> str:
    console = env.consoles["p-kube"]
    return str(console.engine.run_command(console.sid, command, console.slug).get("output") or "")


def _lab(task_id: str):
    return lambda env: env.consoles["p-kube"].done(task_id)[0]


def _nodes_ready(env):
    return "NotReady" not in _kube(env, "kubectl get nodes")


def _node_lost(env):
    return any(line.startswith("gpu-worker-1") and "NotReady" in line for line in _kube(env, "kubectl get nodes").splitlines())


def _bad_release(env):
    pods = _kube(env, "kubectl get pods")
    return any(line.startswith("llm-") and "ImagePull" in line for line in pods.splitlines())


def _no_bad_pod(env):
    return "ImagePull" not in _kube(env, "kubectl get pods")


def _no_token(env):
    return _kube(env, "kubectl get deploy llm -o jsonpath={.spec.template.spec.automountServiceAccountToken}").strip() == "false"


def _two_replicas(env):
    return any(line.split()[:2] == ["llm", "2/2"] for line in _kube(env, "kubectl get deploy llm").splitlines())


AI_SERVICE = Lesson(
    slug="project-ai-inference-gpu", tech="Projects", title="Capstone: an AI inference service on GPU infrastructure",
    level="production", minutes=80,
    summary="From GPU hardware to a served model: sizing, deployment, monitoring, a bad release, a failed server, "
            "hardening, scaling and handover.",
    simple="Make a large model answer requests, then keep it answering when a release or a server fails.",
    analogy="A kitchen: enough ovens for the dish, a way to undo a bad recipe and a plan for a broken oven.",
    why="AI services fail at every layer, from GPU memory to a pulled power cable, and one engineer is asked why.",
    words=(("quantization", "storing weights in fewer bits to save GPU memory"), ("replica", "one running copy"),
           ("rollout undo", "return to the previous release"), ("BMC", "the server's own management controller")),
    diagram="flowchart LR\n  req --> hw[\"GPU servers\"] --> size[\"sizing\"] --> k8s[\"Kubernetes deploy\"] --> mon[\"monitoring\"] --> rel[\"bad release and rollback\"] --> hwf[\"server failure\"] --> sec[\"hardening\"] --> scale --> close[\"handover\"]",
    parts=(("GPU server", "holds the accelerators", "its nodes stop reporting"), ("Deployment", "keeps replicas running", "no self-repair"),
           ("monitoring", "shows the server's health", "the failure goes unseen")),
    failures=(("CrashLoopBackOff", "kubectl logs deploy/llm", "size memory: quantize or add GPUs"),
              ("ImagePullBackOff", "kubectl describe pod", "kubectl rollout undo"),
              ("Node NotReady", "dc list and the monitoring target", "restore the server")),
    real_world="Simulated: no model is loaded and no GPU is used; memory figures are estimates from the manifest.",
    setup=_ai_setup, hostname="ops01",
    consoles=(("p-kube", "k8s-ai-serving-gpu-oom"), ("p-floor", ""), ("p-monitoring", "prom-alert-never-fires"), ("p-change", "")),
    steps=(
        run("requirements", "Stage 1: requirements", "Read them.", ["cat /root/REQUIREMENTS.md"], [r"cat\s+\S*REQUIREMENTS"],
            how="Note the limit of 2 GPUs per replica."),
        run("hardware", "Stage 2: hardware and resources", "List the floor servers and the cluster nodes.",
            ["dc list", "kubectl get nodes"], [r"dc\s+list", r"kubectl\s+get\s+nodes"], how="gpu-node-01 carries cluster nodes."),
        task("diagnose", "Stage 3: why it does not start", "Read the model server's log.",
             _all((_lab("diagnose"), "Read the log: kubectl logs deploy/llm")), ["kubectl logs deploy/llm"],
             ["kubectl logs deploy/llm"]),
        task("sizing", "Stage 4: sizing", "Record the decision in /root/SIZING.txt: quantization= and gpus= per replica.",
             _all((_says("/root/SIZING.txt", "quantization=int8", "gpus=2"), "The log's numbers and the 2 GPU limit leave one choice.")),
             ["echo quantization=int8 > /root/SIZING.txt", "echo gpus=2 >> /root/SIZING.txt"],
             ["fp16 needs more memory per GPU than two GPUs can give."]),
        run("gate", "Stage 5: change control", "Try to change the workload without permission.",
            ["kubectl set env deploy/llm QUANTIZATION=int8"], [r"kubectl\s+set\s+env"], ok_codes=(1,),
            how="Refused until a change is approved."),
        task("approved", "Stage 6: approved change", "Raise a change covering deploy and rollback, then start it.",
             _all((_approved("deploy", "rollback"), "No change in implementation covers deploy and rollback.")),
             [_raise("deploy,rollback", "The LLM service is down and cannot fit its model in GPU memory",
                     "deploy int8 with two GPUs, then roll out and test; roll back if it fails",
                     "kubectl rollout undo to the previous revision"), "chg start CHG0001"],
             ["The plan must mention the deploy and the rollback."]),
        task("deploy", "Stage 7: deploy", "Apply the sizing: int8 and two GPUs.",
             _all((_lab("fits"), "The llm pod is not running and Ready."), (_lab("serves"), "http://llm:8000 does not list the model.")),
             ["kubectl set env deploy/llm QUANTIZATION=int8",
              "kubectl patch deploy llm -p '{\"spec\":{\"template\":{\"spec\":{\"containers\":[{\"name\":\"llm\",\"resources\":{\"limits\":{\"nvidia.com/gpu\":2}}}]}}}}'"],
             ["kubectl set env deploy/llm NAME=value", "Patch the container's nvidia.com/gpu limit."]),
        run("validate", "Stage 8: validation", "Send a request from inside the cluster.",
            ["kubectl exec deploy/toolbox -- curl -s http://llm:8000/v1/models"], [r"kubectl\s+exec\s+deploy/toolbox\s+--\s+curl"],
            how="The model's name comes back."),
        task("monitoring", "Stage 9: monitoring", "Monitor the GPU server as gpu-node-01:9100.",
             _all((_target("gpu-node-01:9100", "up"), "There is no gpu-node-01:9100 target that is up.")),
             _add_target("gpu-node-01:9100"), [f"Edit {_PROM}, then prom reload."]),
        task("badrelease", "Stage 10: a bad release", "Release image tag 9.9 and watch what happens to the old copy.",
             _all((_bad_release, "No llm pod is failing to pull its image.")),
             ["kubectl set image deploy/llm llm=models.local/llm-server:9.9", "kubectl get pods"],
             ["kubectl set image deploy/llm llm=IMAGE:TAG"]),
        task("rollback", "Stage 11: rollback", "Return to the working release.",
             _all((_no_bad_pod, "A pod is still failing to pull its image."), (_lab("serves"), "The service does not answer.")),
             ["kubectl rollout undo deploy/llm", "kubectl get pods"], ["kubectl rollout undo"]),
        task("failure", "Stage 12: a server fails", "Cut power to gpu-node-01 and see it in the cluster and in monitoring.",
             _all((_node_lost, "gpu-worker-1 is still Ready."), (_target("gpu-node-01:9100", "down"), "Monitoring still shows the server up.")),
             ["dc fail gpu-node-01", "kubectl get nodes", "prom targets"], ["dc fail HOST"]),
        task("recover", "Stage 13: recover", "Restore the server and confirm the service.",
             _all((_nodes_ready, "A node is still NotReady."), (_target("gpu-node-01:9100", "up"), "The target is not up."),
                  (_lab("serves"), "The service does not answer.")),
             ["dc restore gpu-node-01", "kubectl get nodes", "prom targets"], ["dc restore HOST"]),
        task("security", "Stage 14: security", "The model server does not call the Kubernetes API: give it no token.",
             _all((_no_token, "The pod still receives a service account token."), (_lab("serves"), "The service does not answer.")),
             ["kubectl patch deploy llm -p '{\"spec\":{\"template\":{\"spec\":{\"automountServiceAccountToken\":false}}}}'"],
             ["automountServiceAccountToken in the pod template."]),
        task("scale", "Stage 15: performance and capacity", "Run two replicas and confirm both are Ready.",
             _all((_two_replicas, "llm does not have 2/2 replicas Ready.")),
             ["kubectl scale deploy llm --replicas=2", "kubectl get deploy llm"], ["kubectl scale"]),
        task("closure", "Stage 16: closure", "Close the change and write /root/RUNBOOK.txt: the server, the sizing and how to roll back.",
             _all((_closed, "The change is still open."),
                  (_says("/root/RUNBOOK.txt", "gpu-node-01", "int8", "rollout undo"), "RUNBOOK.txt needs the server, int8 and rollout undo.")),
             ["chg close CHG0001 'model serves on two replicas, rollback rehearsed'",
              "echo 'llm on gpu-node-01 and gpu-worker-2, int8, 2 GPUs each' > /root/RUNBOOK.txt",
              "echo 'rollback: kubectl rollout undo deploy/llm' >> /root/RUNBOOK.txt"], ["Say what runs where and how to go back."]),
        quiz("why", "Explain it", "The bad release never became Ready. Why did users keep getting answers?",
             ["The image was cached", "A rolling update keeps the old replica until the new one is Ready",
              "Kubernetes rolled back by itself", "Monitoring restarted it"], 1,
             "The Deployment does not remove a working pod until its replacement is Ready. It does not roll back by itself."),
    ),
)


# =========================================================================== 3: datacenter to cloud
_MIG_REQ = """Requirements: move the orders API server to AWS
- source: api-prod-01 (vSphere). Target: an EC2 instance named shop-tf-01, t3.small, built with Terraform
- a VM backup of the source exists before anything changes, and is kept after it is gone
- SSH to the target only from 10.0.0.0/8
- the source is powered off first and deleted only after the target has been checked
- deploy, power-off and delete need an approved change
"""
_SG = (("resource \"aws_security_group\" \"shop\" {", "  name = \"shop-tf-sg\"", "  ingress {", "    from_port = 22",
        "    to_port = 22", "    protocol = \"tcp\"", "    cidr_blocks = [\"0.0.0.0/0\"]", "  }", "}",
        "resource \"aws_instance\" \"shop\" {", "  ami = \"ami-0custom00web0001\"", "  instance_type = \"t3.small\"",
        "  vpc_security_group_ids = [aws_security_group.shop.id]", "  tags = { Name = \"shop-tf-01\" }", "}"))


def _mig_setup(env):
    mkfile(env.state, "/root/REQUIREMENTS.md", _MIG_REQ)


def _instance(env) -> dict:
    out = env.consoles["p-aws"].run(
        "aws ec2 describe-instances --filters Name=tag:Name,Values=shop-tf-01 --output json")[0]
    found = [i for r in json.loads(out).get("Reservations", []) for i in r.get("Instances", [])]
    return next(i for i in found if i["State"]["Name"] in ("pending", "running"))


def _built(env):
    return _instance(env)["InstanceType"] == "t3.small"


def _sg_closed(env):
    out = env.consoles["p-aws"].run("aws ec2 describe-security-groups --filters Name=group-name,Values=shop-tf-sg --output json")[0]
    groups = json.loads(out).get("SecurityGroups", [])
    ranges = [r["CidrIp"] for g in groups for p in g.get("IpPermissions", []) for r in p.get("IpRanges", [])]
    return "10.0.0.0/8" in ranges and "0.0.0.0/0" not in ranges


def _source_down(env):
    return company_env.outage(getattr(env, "env_id", None), "api-prod-01") is not None


def _source_gone(env):
    return not _vm(env, "api-prod-01")


MIGRATION = Lesson(
    slug="project-datacenter-to-cloud", tech="Projects", title="Capstone: migrate a server from the datacenter to AWS",
    level="production", minutes=80,
    summary="Inventory, plan, protect, build with Terraform, secure, cut over, rehearse the way back and decommission.",
    simple="Move a service without losing data and without a moment where nobody can undo it.",
    analogy="Moving house: list the boxes, insure them, check the new locks, then hand back the old keys.",
    why="Migrations fail at the edges: no backup, an open firewall, or an old server deleted too early.",
    words=(("cutover", "the moment the new system takes over"), ("decommission", "removing the old system for good"),
           ("infrastructure as code", "resources described in files and applied")),
    diagram="flowchart LR\n  inv[\"inventory\"] --> plan --> bk[\"backup\"] --> chg[\"change\"] --> tf[\"Terraform build\"] --> sec[\"secure\"] --> cut[\"cutover\"] --> back[\"rollback rehearsal\"] --> del[\"decommission\"] --> close",
    parts=(("Commvault", "keeps the source recoverable", "deletion is final"), ("Terraform", "builds the target repeatably",
                                                                                "a hand-built server nobody can rebuild"),
           ("security group", "limits who reaches the target", "SSH open to the internet")),
    failures=(("Backup refused", "read the reason", "add datastore capacity"), ("Apply refused", "chg list", "approve a change"),
              ("Target exposed", "aws ec2 describe-security-groups", "narrow the range in code and apply")),
    real_world="Simulated: vSphere and AWS are models in one environment. Disk contents are not copied between them; "
               "a real migration adds data replication and a DNS or load balancer switch.",
    setup=_mig_setup, hostname="ops01",
    consoles=(("p-commvault", "cv-vmware-project-protect-drill"), ("p-vsphere", "cv-vmware-project-protect-drill"),
              ("p-terraform", "terraform-import-drift"), ("p-aws", ""), ("p-change", "")),
    cwd="/root/infra",
    steps=(
        run("requirements", "Stage 1: requirements", "Read them.", ["cat /root/REQUIREMENTS.md"], [r"cat\s+\S*REQUIREMENTS"],
            how="Note what must exist before anything is deleted."),
        run("inventory", "Stage 2: inventory", "Read the source VM's size and disks.", ["vc vm show api-prod-01"],
            [r"vc\s+vm\s+show\s+api-prod-01"], how="CPU, memory, disk and address: the target must cover them."),
        task("plan", "Stage 3: plan", "Write /root/MIGRATION.txt with source=, target= and cpu= (the source's real CPU count).",
             _all((lambda e: _says("/root/MIGRATION.txt", "source=api-prod-01", "target=shop-tf-01",
                                   f"cpu={_vm(e, 'api-prod-01')['cpu']}")(e), "MIGRATION.txt needs source=, target= and the real cpu=.")),
             ["echo source=api-prod-01 > /root/MIGRATION.txt", "echo target=shop-tf-01 >> /root/MIGRATION.txt",
              "echo cpu=2 >> /root/MIGRATION.txt"], ["vc vm show tells the CPU count."]),
        task("protect", "Stage 4: protect the source", "Make room on the datastore and complete a VM backup.",
             _all((lambda e: _points(e, API), "There is no VM recovery point of api-prod-01.")),
             [f"cv add-vm {API}", "vc datastore expand datastore-ssd-01 500", f"cv backup {API} Full", f"cv points {API}"],
             ["cv add-vm CLIENT puts it in the backup group.", "If the backup is refused, the reason names the datastore."]),
        run("gate", "Stage 5: change control", "Initialise Terraform, adopt the existing bucket, then try to apply.",
            ["terraform apply -auto-approve"], [r"terraform\s+apply"], ok_codes=(1,), how="Refused until a change is approved."),
        task("approved", "Stage 6: approved change", "Raise and start a change for deploy, poweroff and delete.",
             _all((_approved("deploy", "poweroff", "delete"), "No change in implementation covers deploy, poweroff and delete.")),
             [_raise("deploy,poweroff,delete", "Move the orders API server to AWS before the datacenter contract ends",
                     "deploy with Terraform, power off the source, delete it after checks",
                     "power the source VM on again, or restore it from Commvault"), "chg start CHG0001"],
             ["The plan must mention deploy, power-off and delete."]),
        task("build", "Stage 7: provision the target",
             "In /root/infra add a security group and a t3.small instance named shop-tf-01 to app.tf, then apply.",
             _all((_built, "AWS has no running t3.small instance named shop-tf-01.")),
             ["terraform init", "terraform import aws_s3_bucket.reports acme-reports-prod",
              *[f"echo '{line}' >> app.tf" for line in _SG], "terraform plan", "terraform apply -auto-approve"],
             ["Use ami-0custom00web0001.", "Import what already exists before the first apply."]),
        task("secure", "Stage 8: security assessment", "SSH is open to the world. Restrict it to 10.0.0.0/8 in code and apply.",
             _all((_sg_closed, "shop-tf-sg must allow 10.0.0.0/8 and not 0.0.0.0/0.")),
             ["sed -i 's#0.0.0.0/0#10.0.0.0/8#' app.tf", "terraform apply -auto-approve"], ["Change the code, not the console."]),
        run("validate", "Stage 9: validate the target", "Sign in to the new server.", ["ssh root@shop-tf-01", "exit"],
            [r"ssh\s+root@shop-tf-01", r"exit"], how="It answers before the old one is touched."),
        task("cutover", "Stage 10: cut over", "Power off the source.",
             _all((_built, "Build the target first."), (_source_down, "api-prod-01 is still running.")),
             ["vc vm poweroff api-prod-01", "ssh root@api-prod-01"], ["vc vm poweroff"]),
        task("rehearse", "Stage 11: rehearse the way back", "Power the source on again, sign in, leave, and power it off again.",
             _all((lambda e: any(h["cmd"].startswith("vc vm poweron api-prod-01") for h in e.history), "Power the source on once to prove the way back."),
                  (_source_down, "Finish with the source powered off.")),
             ["vc vm poweron api-prod-01", "ssh root@api-prod-01", "exit", "vc vm poweroff api-prod-01"],
             ["A rollback that was never tried is a hope."]),
        task("decommission", "Stage 12: decommission", "Delete the source VM. Its backup must remain.",
             _all((_source_gone, "api-prod-01 still exists."), (lambda e: _points(e, API), "The recovery point is gone."),
                  (_built, "The target is not running.")),
             ["vc vm delete api-prod-01"], ["vc vm delete"]),
        task("closure", "Stage 13: documentation and closure",
             "Close the change and write /root/CLOSURE.txt: source, target and the source's recovery point id.",
             _all((_closed, "The change is still open."),
                  (_says("/root/CLOSURE.txt", "api-prod-01", "shop-tf-01"), "CLOSURE.txt needs the source and the target."),
                  (_names_point("/root/CLOSURE.txt", API), "CLOSURE.txt does not name a real recovery point (cv points).")),
             ["chg close CHG0001 'target validated, source removed, backup retained'",
              "echo 'api-prod-01 moved to shop-tf-01' > /root/CLOSURE.txt", "echo 'retained rp-1002' >> /root/CLOSURE.txt"],
             ["cv points api-prod-01.fixitlab.local lists the ids."]),
        quiz("why", "Explain it", "Why was the source powered off for a while before it was deleted?",
             ["To save power", "Powering off can be undone in minutes; deletion cannot",
              "AWS requires it", "Commvault requires it"], 1, "Keep the cheap way back until the new system has proven itself."),
    ),
)


# =========================================================================== 4: a security incident
_ATTACKER = "198.51.100.23"
_ALERT = """Alert: api-prod-01 is making periodic connections nobody can explain.
You own the response: find how they got in, keep evidence, contain, remove every foothold, harden and report.
Reset and snapshot need care: a reset needs an approved change.
"""
_IMPLANT = "#!/bin/bash\n# SIMULATED ARTEFACT: stands in for an implant. It only sleeps.\nexec sleep infinity\n"
_UNIT = ("[Unit]\nDescription=System update helper\n\n[Service]\nType=simple\nExecStart=/usr/local/bin/.sysd\n"
         "Restart=always\n\n[Install]\nWantedBy=multi-user.target\n")
_UNIT_PATH = "/etc/systemd/system/sys-update.service"
_KEYS = ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOPSTEAMSIMULATEDKEY ops@fixitlab\n"
         "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAINTRUDERSIMULATEDKEY x@kali\n")
_LOG = "".join(f"Dec 28 02:{m:02d}:11 api-prod-01 sshd[2211]: Failed password for support from {_ATTACKER} port 4{m:02d}22 ssh2\n"
               for m in range(1, 9)) + (
    f"Dec 28 02:09:40 api-prod-01 sshd[2231]: Accepted password for support from {_ATTACKER} port 40922 ssh2\n"
    "Dec 28 02:11:02 api-prod-01 sudo:  support : TTY=pts/1 ; USER=root ; COMMAND=/bin/bash\n"
    "Dec 28 07:30:12 api-prod-01 sshd[3102]: Accepted publickey for root from 10.20.30.10 port 51012 ssh2\n")


def _incident_setup(env):
    s = env.state
    mkfile(s, "/root/ALERT.txt", _ALERT)
    mkfile(s, "/var/log/secure", _LOG, "600")
    mkfile(s, "/usr/local/bin/.sysd", _IMPLANT, "4755")
    add_unit(s, "sys-update", _UNIT, enabled="enabled")
    start_unit(s, "sys-update")
    mkdir(s, "/root/.ssh", "700", "root")
    mkfile(s, "/root/.ssh/authorized_keys", _KEYS, "600")
    mkdir(s, "/etc/sudoers.d", "750", "root")
    mkfile(s, "/etc/sudoers.d/support", "support ALL=(ALL) NOPASSWD: ALL\n", "440")
    mkfile(s, "/etc/ssh/sshd_config.d/10-hardening.conf", "PermitRootLogin yes\n", "600")
    from apps.labs.provisioner.simulation.rhel_os import SimUser

    s.users["support"] = SimUser("support", 1007, 1007, "/home/support", "/bin/bash")
    lw_net.fw(s)


def _exists(path: str):
    return lambda env: text_of(env, path) is not None


def _copied(env):
    kept = [env.state.read_file(p) or "" for p in list(env.state.vfs) if p.startswith("/root/evidence/")]
    return all(any(want in text for text in kept) for want in ("SIMULATED ARTEFACT", "ExecStart=/usr/local/bin/.sysd",
                                                             "INTRUDERSIMULATEDKEY"))


def _hashed(env):
    import hashlib

    sums = text_of(env, "/root/evidence/SHA256SUMS") or ""
    kept = [env.state.read_file(p) or "" for p in list(env.state.vfs)
            if p.startswith("/root/evidence/") and not p.endswith("SHA256SUMS")]
    digests = {hashlib.sha256(t.encode()).hexdigest() for t in kept}
    return len(digests & set(sums.split())) >= 3


def _blocked(env):
    f = lw_net.fw(env.state)
    return all(_ATTACKER in json.dumps(f[side], default=str) for side in ("run", "perm"))


def _clean(env):
    return (_UNIT_PATH not in env.state.vfs and "/usr/local/bin/.sysd" not in env.state.vfs
            and not service_is(env, "sys-update", active="active"))


def _no_key(env):
    keys = text_of(env, "/root/.ssh/authorized_keys") or ""
    return "INTRUDER" not in keys and "OPSTEAM" in keys


def _no_account(env):
    return "support" not in env.state.users and "/etc/sudoers.d/support" not in env.state.vfs


INCIDENT = Lesson(
    slug="project-security-incident", tech="Projects", title="Capstone: a security incident from alert to report",
    level="production", minutes=75,
    summary="Detect, scope, preserve evidence, contain, discover why a first fix fails, eradicate, harden and report.",
    simple="Someone got in. Keep the proof, shut the door, remove what they left and make sure it stays gone.",
    analogy="After a break-in: photograph first, change the locks, then check for a copied key.",
    why="Cleaning too early destroys evidence; cleaning too little lets the intruder return after the next reboot.",
    words=(("persistence", "what lets an intruder stay after a reboot"), ("containment", "stopping further harm"),
           ("eradication", "removing every foothold"), ("chain of custody", "proof the evidence did not change")),
    diagram="flowchart LR\n  alert --> scope --> keep[\"preserve\"] --> contain --> try[\"first fix fails\"] --> erad[\"eradicate\"] --> harden --> verify[\"reboot and verify\"] --> report",
    parts=(("snapshot and copies", "keep what happened", "nothing to investigate"), ("firewall", "cuts the source off", "they watch you clean"),
           ("service manager", "starts things at boot", "the implant returns")),
    failures=(("It came back", "systemctl is-enabled", "disable and remove the unit, not only stop it"),
              ("Cannot prove the file is unchanged", "compare hashes", "hash evidence as you collect it")),
    real_world="Every artefact here is simulated text: the implant only sleeps. Real incidents also involve a team, legal "
               "advice and rebuilding from a known-good image.",
    setup=_incident_setup, hostname="api-prod-01",
    consoles=(("p-vsphere", ""), ("p-change", "")),
    steps=(
        run("requirements", "Stage 1: the alert", "Read it.", ["cat /root/ALERT.txt"], [r"cat\s+\S*ALERT"], how="Your brief."),
        run("detect", "Stage 2: detect", "Read the authentication log.", ["grep -E 'Accepted|sudo' /var/log/secure"],
            [r"grep\s+.*secure"], how="Many failures, then a success, then a root shell."),
        task("scope", "Stage 3: scope", "Write /root/SCOPE.txt with attacker= and account=.",
             _all((_says("/root/SCOPE.txt", f"attacker={_ATTACKER}", "account=support"), "SCOPE.txt needs the source address and the account that was used.")),
             [f"echo attacker={_ATTACKER} > /root/SCOPE.txt", "echo account=support >> /root/SCOPE.txt"],
             ["The line that says Accepted password."]),
        task("preserve", "Stage 4: preserve evidence",
             "Before changing anything, snapshot the VM as forensic and copy the unit, the binary and the keys to /root/evidence with SHA256SUMS.",
             _all((_snapshot("api-prod-01", "forensic"), "Take a vSphere snapshot named forensic."),
                  (_copied, "/root/evidence needs copies of the unit, the binary and authorized_keys."),
                  (_hashed, "/root/evidence/SHA256SUMS needs the SHA-256 of each copy.")),
             ["vc vm snapshot api-prod-01 forensic", "mkdir -p /root/evidence",
              f"cp /usr/local/bin/.sysd {_UNIT_PATH} /root/.ssh/authorized_keys /root/evidence/",
              "sha256sum /root/evidence/.sysd /root/evidence/sys-update.service /root/evidence/authorized_keys > /root/evidence/SHA256SUMS"],
             ["vc vm snapshot api-prod-01 forensic", "sha256sum FILES > /root/evidence/SHA256SUMS"]),
        task("contain", "Stage 5: contain", f"Drop all traffic from {_ATTACKER}, now and permanently.",
             _all((_blocked, "The address is not dropped both now and permanently.")),
             [f"firewall-cmd --permanent --add-rich-rule='rule family=\"ipv4\" source address=\"{_ATTACKER}\" drop'",
              "firewall-cmd --reload"], ["A rich rule with source address and drop."]),
        task("approved", "Stage 6: change control", "Raise and start a change that allows a reset for the response.",
             _all((_approved("reboot"), "No change in implementation covers a reboot.")),
             [_raise("reboot", "Security incident response on api-prod-01", "stop the implant, reboot and verify it is gone",
                     "revert the forensic snapshot"), "chg start CHG0001"], ["actions=reboot"]),
        task("firstfix", "Stage 7: the fix that does not work", "Stop the service, reset the VM and look again.",
             _all((_new_boot, "Reset the VM and run a command in the guest."),
                  (lambda e: service_is(e, "sys-update", active="active"), "Look at sys-update after the reset.")),
             ["systemctl stop sys-update", "vc vm reset api-prod-01", "systemctl is-active sys-update"],
             ["vc vm reset api-prod-01 after stopping the service."]),
        task("eradicate", "Stage 8: eradicate", "Remove the unit, the binary, the intruder's key, the sudo rule and the account.",
             _all((_clean, "The unit or its program is still there."), (_no_key, "Remove only the intruder's key."),
                  (_no_account, "The support account or its sudo rule is still there."), (_copied, "The evidence copies are missing.")),
             ["systemctl disable --now sys-update", f"rm -f {_UNIT_PATH} /usr/local/bin/.sysd", "systemctl daemon-reload",
              "sed -i '/INTRUDER/d' /root/.ssh/authorized_keys", "rm -f /etc/sudoers.d/support", "userdel -r support"],
             ["systemctl disable --now, then remove the files.", "sed -i '/text/d' FILE removes one line."]),
        task("harden", "Stage 9: harden", "Forbid direct root login over SSH.",
             _all((_root_login_off, "PermitRootLogin must be no."), (lambda e: service_is(e, "sshd", active="active"), "sshd is not running.")),
             ["echo 'PermitRootLogin no' > /etc/ssh/sshd_config.d/10-hardening.conf", "systemctl reload sshd"],
             ["Edit the drop-in and reload."]),
        task("verify", "Stage 10: verify", "Reset once more and prove nothing returned and the block survived.",
             _all((lambda e: sum(h["cmd"].startswith("vc vm reset") for h in e.history) >= 2, "Reset the VM again after cleaning."),
                  (_clean, "Something came back."), (_blocked, "The block did not survive the reboot.")),
             ["vc vm reset api-prod-01", "systemctl is-active sys-update || echo gone", "firewall-cmd --list-all"],
             ["Permanent rules survive a reboot; runtime ones do not."]),
        task("report", "Stage 11: report and close", "Close the change and write /root/REPORT.txt: source, persistence and the lesson.",
             _all((_closed, "The change is still open."),
                  (_says("/root/REPORT.txt", _ATTACKER, "sys-update", "disable"), "REPORT.txt needs the address, the unit and why stopping was not enough.")),
             ["chg close CHG0001 'clean after reboot, block persists, evidence hashed'",
              f"echo 'intruder {_ATTACKER} used a guessed password for support' > /root/REPORT.txt",
              "echo 'persistence: sys-update unit; stopping failed, disable and remove worked' >> /root/REPORT.txt"],
             ["What happened, how you know, what stops it happening again."]),
        quiz("why", "Explain it", "Why collect evidence before blocking and cleaning?",
             ["It is faster", "Cleaning changes or destroys what shows how far the intruder got",
              "The firewall needs it", "Snapshots block attackers"], 1,
             "Without it you cannot tell what was taken or whether every foothold was found."),
    ),
)

LESSONS = (API_PLATFORM, AI_SERVICE, MIGRATION, INCIDENT)
