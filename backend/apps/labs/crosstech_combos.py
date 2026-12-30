"""Composed cross-technology labs: each combines fault blocks (crosstech_blocks.py) from two or more tools.

`register_all()` turns each entry of COMBOS into ordinary side registrations plus a `crosstech.Cross`. `fixes(slug)` returns the
documented repair per side, which the tests and tools/verify_labs.py replay.
"""
from __future__ import annotations

from dataclasses import dataclass

from apps.vmware_sim import datacenter_labs as dl

from . import crosstech
from . import crosstech_blocks as B
from . import crosstech_hostsim  # noqa: F401 - registers the GPU and container commands before any host is restored
from .crosstech import Cross, Host

LIMITS = ["Each tool is a training model with its own state: the check reads all of them, but the tools do not push changes "
          "into one another the way real infrastructure would."]

# Order matters for the lab page: the first console opens as the main view, the rest as companions.
_CONSOLE_ORDER = ("cicd", "monitoring", "k8s", "awx", "aws", "terraform", "baremetal", "vmware", "datacenter")


@dataclass
class Combo:
    slug: str
    title: str
    tech: str
    difficulty: str
    story: str
    blocks: list            # factories, built at registration
    host: str = ""          # hostname of the lab terminal when there is a Linux side


COMBOS: dict[str, Combo] = {}
BLOCKS: dict[str, list] = {}


def _c(slug, title, tech, difficulty, story, *blocks, host=""):
    COMBOS[slug] = Combo(slug, title, tech, difficulty, story, list(blocks), host)


b = lambda fn, *args: (lambda: fn(*args))  # noqa: E731 - a block is built only when the registry is

W1, W2, DB, GPU, APP = "srv-r01-u12", "srv-r01-u14", "srv-r02-u10", "srv-r03-u08", "srv-r05-u10"

# ── AWS + Terraform + Kubernetes ────────────────────────────────────────────
_c("xt-aws-tf-k8s-storefront-release", "Storefront Release Day: Edge Security Group, Artifact Bucket and a Stuck Rollout", "kubernetes", "hard",
   "The new storefront goes live today and three prerequisites are not met.",
   b(B.a_web_sg, "01", "shop-edge", "i-0aa00000000000001", "172.31.9.11"), b(B.t_bucket, "artifacts", "acme-shop-artifacts-prod"),
   b(B.k_image, "shop", "cart", "2.3.0", "2.3.0-rc9"))
_c("xt-aws-tf-k8s-export-exposure", "Data Exposure Response Across S3, the API Security Group and the Cluster", "kubernetes", "hard",
   "An external researcher reported exposed customer data, and the same review found two more problems.",
   b(B.a_bucket, "acme-customer-exports"), b(B.t_sg, "api", "partner-api", 8443), b(B.k_selector, "partner", "partner-api", "partnerapi"))
_c("xt-aws-tf-k8s-upload-pipeline", "Upload Pipeline Down: IAM Role, Log Retention and the Ingest Workers", "kubernetes", "medium",
   "Nightly uploads stopped, and the audit of the same pipeline is due today.",
   b(B.a_role, "nightly-uploader", "acme-nightly-backups"), b(B.t_log, "ingest", "/acme/ingest", 30),
   b(B.k_secret, "ingest", "ingest-worker", "ingest-db"))
_c("xt-aws-tf-k8s-order-processing", "Orders Stuck: Database Access, Queue Timeout and Crashing Consumers", "kubernetes", "hard",
   "Orders are accepted but never fulfilled.",
   b(B.a_rds, "04"), b(B.t_queue, "orders", "orders-events"), b(B.k_oom, "orders", "order-consumer", "128Mi", 300))
_c("xt-aws-tf-k8s-silent-outage", "The Outage Nobody Saw: Alarm, Report Bucket and Readiness", "kubernetes", "medium",
   "Last night's payment outage was found by a customer.",
   b(B.a_alarm, "payments-cpu-high", "CPUUtilization", 99, 80, "05"), b(B.t_bucket, "reports", "acme-incident-reports-prod"),
   b(B.k_probe, "payments", "gateway", "/ready"))
_c("xt-aws-tf-k8s-compliance-sweep", "Compliance Sweep: Public Bucket, Audit Log Retention and Ledger Isolation", "kubernetes", "medium",
   "The quarterly compliance sweep left three findings open on the billing platform.",
   b(B.a_bucket, "acme-billing-statements"), b(B.t_log, "billing", "/acme/billing", 90), b(B.k_netpol, "billing", "ledger"))

# ── Docker + Kubernetes + CI/CD ─────────────────────────────────────────────
_c("xt-docker-cicd-k8s-orders-release", "Ship the Release: Broken Image Build, Wrong Deploy Tag and a Bad Image in Staging", "devops", "hard",
   "The release is blocked at every stage.",
   b(B.l_image_build, "orders-worker", 9000, "1.8.0"), b(B.c_block, "tag"), b(B.k_image, "staging", "orders-worker", "1.8.0", "1.8"),
   host="build-01")
_c("xt-docker-cicd-k8s-catalog-token", "Registry Login Fails, the Catalog Image Will Not Build and Its Service Refuses", "devops", "hard",
   "Nothing about the catalog service can be released.",
   b(B.l_image_build, "catalog", 8080, "3.1.0"), b(B.c_block, "secret"), b(B.k_targetport, "staging", "catalog", 8080, 80),
   host="build-01")
_c("xt-docker-cicd-k8s-silent-pipeline", "Pushes Stopped Deploying and the Search Indexer Is Not Running", "devops", "hard",
   "The team merged three times today and nothing changed anywhere.",
   b(B.l_image_build, "indexer", 7700, "0.9.4"), b(B.c_block, "branch"), b(B.k_config, "search", "indexer", "INDEX_BUCKET", "search-index-prod"),
   host="build-02")
_c("xt-docker-cicd-k8s-kubeconfig", "Deploy Job Cannot Reach the Cluster and Staging Never Turns Ready", "devops", "medium",
   "The build half of the pipeline works; everything after it does not.",
   b(B.l_image_build, "invoices", 8000, "2.0.1"), b(B.c_block, "kube"), b(B.k_probe, "staging", "invoices", "/status"),
   host="build-02")
_c("xt-docker-cicd-k8s-report-renderer", "Report Renderer: Image Build, Deploy Tag and OOM Kills", "devops", "hard",
   "Month-end reports are due and the renderer cannot be released or kept running.",
   b(B.l_image_build, "renderer", 5000, "4.2.0"), b(B.c_block, "tag"), b(B.k_oom, "reports", "renderer", "96Mi", 280),
   host="build-03")
_c("xt-docker-cicd-k8s-notifier", "Notifier Release: Token Name, Dockerfile and a Service With No Endpoints", "devops", "medium",
   "The notifier fix has to reach users today.",
   b(B.l_image_build, "notifier", 8081, "1.2.7"), b(B.c_block, "secret"), b(B.k_selector, "staging", "notifier", "notify"),
   host="build-03")

# ── NVIDIA + CUDA + Docker + Kubernetes ─────────────────────────────────────
_c("xt-nvidia-node-bringup", "Bring a GPU Node Back: Driver, Container Runtime and Device Plugin", "gpu", "hard",
   "After a kernel update the H100 node gpu-nvidia-01 serves nothing.",
   b(B.l_nvidia_driver), b(B.l_nvidia_runtime, "cuda12.4"), b(B.k_gpu_plugin, "nvidia"), host="gpu-nvidia-01")
_c("xt-nvidia-runtime-and-scheduling", "Containers See No GPU and the Inference Pod Stays Pending", "gpu", "medium",
   "A freshly installed GPU node was handed over half configured.",
   b(B.l_nvidia_runtime, "cuda12.2"), b(B.k_gpu_pod, "inference", "scorer", "nvidia"), host="gpu-nvidia-01")
_c("xt-nvidia-cuda-mismatch-pod", "CUDA Newer Than the Driver, Plus a Pod That Never Schedules", "gpu", "medium",
   "The new model build fails on the node and its Kubernetes copy does not start either.",
   b(B.l_nvidia_cuda), b(B.k_gpu_pod, "inference", "ranker", "nvidia"), host="gpu-nvidia-01")
_c("xt-nvidia-cuda-mismatch-plugin", "CUDA Requirement Error and a Node That Advertises No GPUs", "gpu", "medium",
   "Both the Docker fallback and the cluster path to the GPUs are broken.",
   b(B.l_nvidia_cuda), b(B.k_gpu_plugin, "nvidia"), host="gpu-nvidia-01")
_c("xt-nvidia-nouveau-and-pending", "nouveau Took the GPUs and the Embedding Service Is Pending", "gpu", "medium",
   "The node rebooted over the weekend and came back without its GPUs.",
   b(B.l_nvidia_driver), b(B.k_gpu_pod, "search", "embedder", "nvidia"), host="gpu-nvidia-01")
_c("xt-nvidia-driver-cuda-secret", "Driver, CUDA Image and the Serving Pod's Password", "gpu", "hard",
   "Model serving is down on the GPU node after a rushed maintenance window.",
   b(B.l_nvidia_driver), b(B.l_nvidia_cuda), b(B.k_secret, "serving", "model-api", "features-db"), host="gpu-nvidia-01")

# ── AMD + ROCm + containers + Kubernetes ────────────────────────────────────
_c("xt-amd-driver-and-plugin", "MI300X Node: amdgpu Blacklisted and No GPUs in the Cluster", "amd", "medium",
   "The MI300X node gpu-amd-01 has been useless since a debugging session.",
   b(B.l_amd_driver), b(B.k_gpu_plugin, "amd"), host="gpu-amd-01")
_c("xt-amd-kfd-permissions-and-pod", "ROCm Permission Denied for a User and a Pending amd.com/gpu Pod", "amd", "medium",
   "The research team cannot use the AMD node, neither from a shell nor from the cluster.",
   b(B.l_amd_group, "mluser"), b(B.k_gpu_pod, "research", "trainer", "amd"), host="gpu-amd-01")
_c("xt-amd-rocm-image-and-pod", "ROCm Container Without Devices and a Pod That Will Not Schedule", "amd", "medium",
   "The migration from NVIDIA to AMD left both deployment paths broken.",
   b(B.l_amd_container), b(B.k_gpu_pod, "serving", "llm-server", "amd"), host="gpu-amd-01")
_c("xt-amd-rocm-image-and-plugin", "Old ROCm Image in the Start Script and a Missing AMD Device Plugin", "amd", "medium",
   "The AMD node was rebuilt from an outdated runbook.",
   b(B.l_amd_container), b(B.k_gpu_plugin, "amd"), host="gpu-amd-01")
_c("xt-amd-driver-group-oom", "ROCm From the Ground Up: Module, Group Access and a Crashing Preprocessor", "amd", "hard",
   "Nothing on the AMD training platform works this morning.",
   b(B.l_amd_driver), b(B.l_amd_group, "trainer"), b(B.k_oom, "research", "preprocessor", "128Mi", 320), host="gpu-amd-01")
_c("xt-amd-driver-and-monitoring", "AMD GPUs Missing and the GPU Metrics Are Not Scraped", "amd", "medium",
   "The AMD node lost its GPUs and nobody noticed, because it was never monitored.",
   b(B.l_amd_driver), b(B.m_missing_job, "amd-gpu", "gpu-amd-01", 5000), host="gpu-amd-01")

# ── Ansible + AWX + Terraform ───────────────────────────────────────────────
_c("xt-awx-tf-template-path-and-sg", "Release Never Lands and the Security Group Blocks the New Port", "ansible", "medium",
   "Release 3.0.0 has to be on both web servers and reachable on its new port.",
   b(B.w_block, "playvar", "3.0.0"), b(B.t_sg, "web", "release-web", 8443))
_c("xt-awx-tf-limit-and-bucket", "Half the Fleet Is Skipped and the Release Bucket Is Missing", "ansible", "medium",
   "Release 3.1.0 is only partly out, and its artifact bucket was never created.",
   b(B.w_block, "limit", "3.1.0"), b(B.t_bucket, "releases", "acme-release-artifacts-prod"))
_c("xt-awx-tf-disabled-host-and-logs", "A Silent Skipped Host and One Day of Deployment Logs", "ansible", "medium",
   "The 3.2.0 audit found an outdated server and almost no logs.",
   b(B.w_block, "disabled", "3.2.0"), b(B.t_log, "deploy", "/acme/deployments", 30))
_c("xt-awx-tf-become-and-queue", "Permission Denied in AWX and Duplicate Messages From SQS", "ansible", "medium",
   "The 3.3.0 rollout fails, and the workers behind it process everything twice.",
   b(B.w_block, "become", "3.3.0"), b(B.t_queue, "deploy", "deploy-events"))
_c("xt-awx-tf-linux-inventory-handover", "Release, State Bucket and the Control Node's Inventory", "ansible", "hard",
   "The release tooling is being handed to a new team and three things are wrong.",
   b(B.w_block, "playvar", "3.4.0"), b(B.t_bucket, "state_archive", "acme-ansible-state-archive"),
   b(B.l_inventory, "app", "10.30.4.31", "10.30.4.99"), host="control-01")
_c("xt-awx-tf-linux-canary", "Canary Release: Job Limit, Firewall Rules in Code and a Stopped Agent", "ansible", "hard",
   "The 3.5.0 canary cannot proceed.",
   b(B.w_block, "limit", "3.5.0"), b(B.t_sg, "canary", "canary-web", 9443), b(B.l_agent, "deploy-agent", 7070, "The deployment agent"),
   host="control-01")

# ── monitoring combinations ─────────────────────────────────────────────────
_c("xt-mon-linux-node-exporter", "Target Down: Wrong Scrape Port and a Stopped Exporter", "prometheus", "medium",
   "The dashboards for one server are empty, for two separate reasons.",
   b(B.m_target, "node-2", 9200), b(B.l_agent, "node_exporter", 9100, "The metrics exporter"), host="node-2")
_c("xt-mon-k8s-new-service", "A New Service With No Metrics and No Running Pods", "prometheus", "medium",
   "The fulfilment service was announced yesterday; it is neither running nor monitored.",
   b(B.m_missing_job, "fulfilment", "fulfil-1", 8080), b(B.k_config, "fulfilment", "fulfil-api", "WAREHOUSE", "eu-central"))
_c("xt-mon-datacenter-psu", "A Dead Power Supply and a NodeDown Alert That Cannot Fire", "prometheus", "medium",
   "A power supply failed days ago and monitoring would not even notice if the whole server died.",
   b(B.m_rule), b(B.d_part, "psu", APP, "app-prod-01"))
_c("xt-mon-aws-paging", "Nobody Was Paged: Alertmanager Route and the CloudWatch Alarm", "prometheus", "medium",
   "Two monitoring systems watched the outage and neither reached the on-call engineer.",
   b(B.m_route, "critical", "team-pager"), b(B.a_alarm, "orders-disk-queue", "DiskQueueDepth", 1000, 10, "34"))
_c("xt-mon-aws-new-edge", "New Edge Server: HTTPS Closed and Not Scraped", "prometheus", "medium",
   "A new edge server was launched without the finishing steps.",
   b(B.m_missing_job, "edge", "edge-1", 8080), b(B.a_web_sg, "35", "edge", "i-0aa00000000000035", "172.31.9.35"))
_c("xt-mon-k8s-warning-route-oom", "Warnings Go to the Wrong Place While Pods Are OOM Killed", "prometheus", "medium",
   "The team never saw the warnings about its own crashing service.",
   b(B.m_route, "warning", "team-slack"), b(B.k_oom, "analytics", "aggregator", "160Mi", 400))
_c("xt-mon-linux-silent-rule", "A Failed Metrics Gateway and an Alert With the Wrong Label", "prometheus", "medium",
   "The gateway on this host died and the alerting that should cover it is wrong too.",
   b(B.m_rule, "node-exporter", "5m"), b(B.l_env, "metrics-gateway", "LISTEN_PORT", "90911", "9091", "It refuses to start with an invalid port."),
   host="node-1")
_c("xt-mon-datacenter-cable", "Unseated Cable on a Server and a Wrong Scrape Port in Prometheus", "prometheus", "medium",
   "Two Targets-page problems were reported as one.",
   b(B.m_target, "node-3", 9101), b(B.d_part, "cable", W2, "esxi-02"))
_c("xt-mon-tf-routing-retention", "Pages Are Lost and Alert Logs Are Kept for One Day", "prometheus", "medium",
   "The incident review could not reconstruct what was alerted or who was told.",
   b(B.m_route, "critical", "team-pager"), b(B.t_log, "alerts", "/acme/alerting", 90))

# ── Linux + networking ──────────────────────────────────────────────────────
_c("xt-net-vlan-and-stale-hosts", "Switch Port in the Wrong VLAN and a Stale Hosts Entry", "networking", "medium",
   "web-prod-02, a virtual machine on host esxi-02, dropped off the network, and even after that its application would not find the database.",
   b(B.d_vlan, 2, 10), b(B.l_hosts, "db.internal", "10.20.0.31", "10.20.0.77", "webapp"), host="web-prod-02")
_c("xt-net-aws-edge-and-resolver", "Cloud Security Group and the On-Host Name Entry", "networking", "medium",
   "The hybrid link between the branch server and the cloud edge is broken at both ends.",
   b(B.a_web_sg, "41", "vpn-portal", "i-0aa00000000000041", "172.31.9.41"),
   b(B.l_hosts, "portal.internal", "172.31.9.41", "172.31.9.199", "portal-sync"), host="branch-01")
_c("xt-net-vsphere-gateway", "Powered-Off VM and a Server With the Wrong Gateway", "networking", "medium",
   "The monitoring VM was never brought back and the jump host cannot route to it.",
   b(B.v_vm, "monitor-prod-01", 8, "pre-resize"), b(B.l_route, "10.20.0.1", "10.20.0.53", "10.20.0.2", "10.20.0.99"), host="jump-01")
_c("xt-net-cable-and-agent", "Data Cable Unseated and the Backup Agent Unreachable", "networking", "easy",
   "Backups of db-prod-01 fail at both the physical and the service level.",
   b(B.d_part, "cable", DB, "db-prod-01"), b(B.l_agent, "backup-agent", 9102, "The backup agent"), host="db-prod-01")
_c("xt-net-k8s-port-and-hosts", "Wrong Target Port in the Cluster and a Stale Entry on the Client Host", "networking", "medium",
   "The internal API cannot be used from inside or outside the cluster.",
   b(B.k_targetport, "internal", "directory", 8080, 9090), b(B.l_hosts, "directory.internal", "10.20.0.40", "10.20.0.4", "directory-sync"),
   host="client-01")
_c("xt-linux-aws-database-path", "Cloud Database Access and a Service That Fails on Its Settings", "linux", "medium",
   "The reporting stack cannot read the database.",
   b(B.a_rds, "45"), b(B.l_env, "report-collector", "DB_PORT", "3306", "5432", "It was copied from a MySQL host."), host="report-01")

# ── MAAS + Ansible ──────────────────────────────────────────────────────────
_c("xt-provision-awx-disabled-host", "Provision a Node and Stop AWX From Skipping a Server", "baremetal", "medium",
   "Capacity is short: one node is unprovisioned and one existing server is silently skipped by automation.",
   b(B.b_deploy, "gpu-node-11", "10.10.20.21"), b(B.w_block, "disabled", "4.0.0"))
_c("xt-provision-awx-privilege", "Deploy a New Node and Fix the AWX Privilege Escalation", "baremetal", "medium",
   "The hardware arrived, but neither provisioning nor configuration has happened.",
   b(B.b_deploy, "gpu-node-12", "10.10.20.22"), b(B.w_block, "become", "4.1.0"))
_c("xt-provision-awx-playbook", "Commission, Deploy and Release Through AWX", "baremetal", "medium",
   "A node joins the pool on the day of a release whose playbook is wrong.",
   b(B.b_deploy, "cpu-node-21", "10.10.30.21"), b(B.w_block, "playvar", "4.2.0"))
_c("xt-provision-ansible-inventory-agent", "New Node in MAAS, Old Address in the Inventory", "baremetal", "medium",
   "A replacement node must be provisioned and handed to configuration management.",
   b(B.b_deploy, "gpu-node-13", "10.10.20.23"), b(B.l_inventory, "gpu", "10.10.20.23", "10.10.20.51"), host="control-02")
_c("xt-vsphere-awx-controller-window", "Maintenance Window: VM Sizing in vSphere and a Job Limit in AWX", "vmware", "medium",
   "Two changes from the last maintenance window were never finished.",
   b(B.v_vm, "monitor-prod-01", 8, "pre-release"), b(B.w_block, "limit", "4.3.0"))


# ── registration ────────────────────────────────────────────────────────────

def _join(preds):
    def check(state):
        for pred in preds:
            ok, why = pred(state)
            if not ok:
                return False, why
        return True, ""
    return check


def _compose(blocks):
    def setup(state):
        for blk in blocks:
            if blk.setup:
                blk.setup(state)
    return setup


def _tasks(blocks):
    return [(f"{blk_no}{tid}", text, hint, pred) for blk_no, blk in blocks for tid, text, hint, pred in blk.tasks]


def _workload_namespaces(state: dict) -> set[str]:
    from apps.vmware_sim import k8s_model as M
    return {d["metadata"].get("namespace", "") for d in M.listing(state, "Deployment")}


def _register_side(slug: str, side: str, title: str, ticket: str, numbered: list) -> None:
    blocks = [blk for _n, blk in numbered]
    tasks = _tasks(numbered)
    constraints = [c for blk in blocks for c in blk.constraints]
    name = f"{crosstech.SIDE_NAMES[side]} side"
    if side == "k8s":
        from apps.vmware_sim import k8s_labs, k8s_world

        def setup(state, run=_compose(blocks)):
            platform = _workload_namespaces(state)  # the cluster's own add-ons, before the ticket's workloads
            run(state)
            # The console lists one namespace at a time: open it on the ticket's (kube-system for a device plugin alone).
            state["lab_ns"] = min(_workload_namespaces(state) - platform, default="kube-system")
            k8s_world.finish_setup(state)
        k8s_labs.LABS.register_cross(slug, title=name, ticket=ticket, setup=setup, tasks=tasks, constraints=constraints, limitations=LIMITS)
    elif side == "aws":
        from apps.vmware_sim import aws_labs

        def setup(state, run=_compose(blocks)):
            aws_labs.fresh_world(state)
            run(state)
        aws_labs.LABS.register_cross(slug, title=name, ticket=ticket, setup=setup, tasks=tasks, constraints=constraints, limitations=LIMITS)
    elif side == "terraform":
        from apps.vmware_sim import terraform_labs as tl
        from apps.vmware_sim.terraform_graded import pred
        from apps.vmware_sim.terraform_labs_core import HEAD, INIT_APPLY
        code = HEAD + '\nresource "aws_s3_bucket" "assets" {\n  bucket = "acme-assets-baseline"\n}\n' + "".join(blk.hcl for blk in blocks)

        def clean(p):
            plan = p.plan()
            return plan.clean, "" if plan.clean else plan.why()

        def kept(p):
            return (True, "") if p.res("aws_s3_bucket.assets") else (False, "the existing assets bucket was destroyed or removed from state")
        tl.LABS.register_cross(slug, title=name, ticket=ticket, setup=lambda state: tl.bootstrap(state, code, steps=INIT_APPLY),
                               tasks=tasks, constraints=[pred(clean), pred(kept), *constraints], limitations=LIMITS)
    elif side == "monitoring":
        from apps.vmware_sim import monitoring_labs
        setup = B.monitoring_world(blocks)
        monitoring_labs.LABS.register_cross(slug, title=name, ticket=ticket, setup=setup, tasks=tasks, constraints=constraints,
                                            limitations=LIMITS)
    elif side == "cicd":
        from apps.vmware_sim import cicd_labs
        cicd_labs.LABS.register_cross(slug, title=name, ticket=ticket, setup=_compose(blocks), tasks=tasks, constraints=constraints,
                                      limitations=LIMITS)
    elif side == "awx":
        from apps.vmware_sim import awx_labs
        awx_labs.LABS.register_cross(slug, title=name, ticket=ticket, setup=_compose(blocks), tasks=tasks, constraints=constraints,
                                     limitations=LIMITS)
    elif side == "baremetal":
        from apps.vmware_sim.baremetal_labs import LABS as BM
        BM.register_cross(slug, title=name, ticket=ticket, setup=_compose(blocks), tasks=tasks, constraints=constraints,
                          limitations=LIMITS)
    elif side == "datacenter":
        mine = {blk.asset or W1 for blk in blocks} | {W2 for blk in blocks if not blk.asset}
        hidden, dl.LABS = dl.LABS, dl.CROSS
        try:
            dl.register(slug, title=name, ticket=ticket, setup=_compose(blocks), tasks=tasks,
                        constraints=[lambda s: dl.all_other_servers_up(s, mine), *constraints], limitations=LIMITS)
        finally:
            dl.LABS = hidden
    elif side == "vmware":
        from apps.vmware_sim import vmware_labs as vl
        names = ("db-prod-01", "api-prod-01", "monitor-prod-01", "web-prod-01")

        def setup(state, run=_compose(blocks)):
            run(state)
            state["xt_before"] = {v["name"]: [v.get("power"), v.get("cpu"), v.get("memory_mb")] for v in state.get("vms", [])
                                  if v["name"] in names and v.get("power") == "poweredOn"}

        def untouched(state):
            for v in state.get("vms", []):
                before = (state.get("xt_before") or {}).get(v["name"])
                if before and [v.get("power"), v.get("cpu"), v.get("memory_mb")] != before:
                    return False, f"{v['name']} was changed; it is not part of this ticket"
            return True, ""
        vl.CROSS[slug] = {"ticket": ticket, "setup": setup, "tasks": tasks, "constraints": [untouched, *constraints]}
    else:
        raise ValueError(f"{slug}: unknown side {side}")


def _keeps_ssh(state):
    from .provisioner.simulation import lw_net
    fw = lw_net.fw(state)
    return (True, "") if fw["running"] and "ssh" in fw["run"]["public"]["services"] else (False, "the firewall was stopped or SSH was closed")


def _host_setup(blocks):
    def setup(state):
        _compose(blocks)(state)
    return setup


def register_all() -> None:
    for slug, combo in COMBOS.items():
        if slug in crosstech.LABS:
            continue
        blocks = [factory() for factory in combo.blocks]
        BLOCKS[slug] = blocks
        sides: dict[str, list] = {}
        for n, blk in enumerate(blocks, 1):
            sides.setdefault(blk.side, []).append((f"b{n}-", blk))
        ticket = combo.story + " " + " ".join(blk.ticket for blk in blocks)
        for side, numbered in sides.items():
            if side != "linux":
                _register_side(slug, side, combo.title, ticket, numbered)
        host = None
        if "linux" in sides:
            mine = [blk for _n, blk in sides["linux"]]
            tasks = _tasks(sides["linux"])
            host = Host(combo.host, _host_setup(mine), tasks, _join([_keeps_ssh, *[c for blk in mine for c in blk.constraints]]))
        consoles = tuple(k for k in _CONSOLE_ORDER if k in sides)
        crosstech.register(Cross(slug, combo.title, ticket, consoles, host, limitations=LIMITS))


def fixes(slug: str) -> dict:
    """{side: documented steps}. Console steps are (action, payload) pairs; linux and k8s steps are command lines."""
    out: dict[str, list] = {}
    for blk in BLOCKS[slug]:
        factory = getattr(blk, "fix_factory", None)
        out.setdefault(blk.side, []).extend(factory() if factory else blk.fix)
    if "awx" in out:
        out["awx"].append(("__wait__", {}))
    if "terraform" in out:
        out["terraform"].append(("terraform_cli", {"command": "terraform apply -auto-approve"}))
    return out


register_all()
