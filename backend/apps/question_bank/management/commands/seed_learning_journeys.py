"""Management command: seed_learning_journeys

Authors a small, curated set of named, role-based Learning Journeys that BUNDLE
already-existing FixitLab content (a Zero-to-Hero tutorial course + a
difficulty-ordered set of scenarios + a capstone project + the matching
certification track) into a single milestone path.

Every reference below points at REAL, already-seeded content — the slugs were
confirmed against a fully-seeded catalog (seed_scenarios / seed_projects /
seed_certifications / seed_tutorials). Journeys own no content: they reference
it loosely by slug, so a missing/renamed target degrades gracefully rather than
404-ing the whole journey.

Idempotent: update_or_create on the journey slug, and steps are fully rebuilt
each run so re-seeding always converges to the authored definition.

Usage:
    python manage.py seed_learning_journeys
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.question_bank.models import (
    LearningJourney,
    JourneyStep,
    Technology,
)
from apps.question_bank.retired_scenario_map import repoint


# ─── Authored journeys ───────────────────────────────────────────────────────
#
# Each step's ``ref``/``refs`` were verified to exist in the seeded catalog:
#   * tutorial_course -> course_slug from apps.tutorials course catalog
#   * scenarios       -> Scenario.slug (difficulty-ordered easy->medium->hard)
#   * project         -> Project.slug (a capstone where one exists)
#   * certification   -> CertificationTrack.slug
#   * milestone       -> no ref (an achievement marker)
#
JOURNEYS = [
    {
        "slug": "junior-linux-admin-rhcsa",
        "title": "Junior Linux Admin → RHCSA",
        "role_label": "Junior Linux Admin",
        "level": "beginner",
        "primary_tech": "linux",
        "description": (
            "Go from zero Linux to a job-ready junior administrator and sit the "
            "RHCSA mock exam. Learn the fundamentals, ramp through hands-on labs "
            "easy → hard, build a real server, then prove it on the certification "
            "track."
        ),
        "steps": [
            {"kind": "tutorial_course", "title": "Learn the fundamentals: Linux SysAdmin Zero-to-Hero",
             "ref": "linux-sysadmin-zero-hero", "est": 600,
             "description": "Work through the full Linux SysAdmin course from first login to services and storage."},
            {"kind": "scenarios", "title": "Warm-up labs: users, permissions & services",
             "refs": ["academy-linux-001-learn-users-groups",
                      "lx-acl-shared-dir",
                      "lx-unit-bad-execstart"], "est": 120,
             "description": "Difficulty-ordered starter labs — users/groups, permissions/ACLs, and systemd services."},
            {"kind": "scenarios", "title": "Level up: networking & firewalld hardening",
             "refs": ["lx-fw-zone-persist"], "est": 60,
             "description": "A harder lab: secure the box with firewalld and fix networking."},
            {"kind": "project", "title": "Build a real server from zero",
             "ref": "linux-fundamentals-first-server", "est": 180,
             "description": "Guided project: provision and configure your first production-shaped Linux server."},
            {"kind": "project", "title": "Storage engineering: LVM, filesystems & quotas",
             "ref": "linux-lvm-storage-build", "est": 240,
             "description": "Capstone-style storage build to consolidate the RHCSA storage domain."},
            {"kind": "certification", "title": "Earn it: RHCSA certification track",
             "ref": "rhcsa", "est": 180,
             "description": "Run the objective-mapped RHCSA labs and take the timed mock exam."},
            {"kind": "milestone", "title": "Milestone: RHCSA-ready Junior Linux Admin",
             "est": None,
             "description": "You can administer a Linux server end-to-end and have passed the RHCSA mock exam."},
        ],
    },
    {
        "slug": "cloud-engineer-terraform-aws",
        "title": "Cloud Engineer → Terraform Associate",
        "role_label": "Cloud Engineer",
        "level": "intermediate",
        "primary_tech": "terraform",
        "description": (
            "Become a cloud engineer who provisions infrastructure as code. Learn "
            "Terraform and AWS, ramp through IaC labs, ship a full 3-tier VPC "
            "capstone, and certify with the Terraform Associate track."
        ),
        "steps": [
            {"kind": "tutorial_course", "title": "Learn IaC: Terraform Zero-to-Hero",
             "ref": "terraform-iac-zero-hero", "est": 540,
             "description": "The full Terraform course: providers, state, modules, and remote backends."},
            {"kind": "tutorial_course", "title": "Learn the platform: AWS Cloud Zero-to-Hero",
             "ref": "aws-cloud-zero-hero", "est": 540,
             "description": "Core AWS: EC2, S3, VPC networking, and IAM — the substrate your Terraform manages."},
            {"kind": "scenarios", "title": "Terraform labs: providers → variables → remote backend",
             "refs": ["terraform-provider-version-conflict",
                      "tf-variable-validation-types",
                      "terraform-remote-state-empty"], "est": 150,
             "description": "Difficulty-ordered Terraform labs from first apply to a secured remote backend."},
            {"kind": "project", "title": "Provision a full 3-tier VPC with Terraform",
             "ref": "terraform-3tier-vpc-iac", "est": 240,
             "description": "Build a real multi-tier network entirely as code."},
            {"kind": "project", "title": "Capstone: IaC to Live — Terraform → Ansible → App → Monitoring",
             "ref": "capstone-terraform-ansible-app-monitoring", "est": 360,
             "description": "End-to-end capstone: provision with Terraform, configure with Ansible, deploy, and observe."},
            {"kind": "certification", "title": "Earn it: Terraform Associate track",
             "ref": "terraform-associate", "est": 180,
             "description": "Objective-mapped Terraform Associate labs plus the timed mock exam."},
            {"kind": "milestone", "title": "Milestone: Certified Cloud Engineer",
             "est": None,
             "description": "You can design and provision multi-tier cloud infrastructure as code and passed the Terraform Associate mock."},
        ],
    },
    {
        "slug": "kubernetes-sre-cka",
        "title": "Kubernetes SRE → CKA",
        "role_label": "Kubernetes SRE",
        "level": "advanced",
        "primary_tech": "kubernetes",
        "description": (
            "Operate Kubernetes in production and pass the CKA. Learn the platform, "
            "ramp through pods → services → secrets, run an autoscaling & "
            "observability capstone, and certify."
        ),
        "steps": [
            {"kind": "tutorial_course", "title": "Learn the platform: Kubernetes Zero-to-Hero",
             "ref": "kubernetes-platform-zero-hero", "est": 600,
             "description": "The full Kubernetes course: pods, deployments, services, storage, and RBAC."},
            {"kind": "scenarios", "title": "Core labs: pods → services",
             "refs": ["k8s-crashloop-bad-command",
                      "k8s-service-selector-typo"], "est": 100,
             "description": "Difficulty-ordered Kubernetes labs from first pod to service endpoints."},
            {"kind": "project", "title": "Deploy a full app stack on Kubernetes",
             "ref": "k8s-full-stack-deploy", "est": 300,
             "description": "Ship a real multi-service application onto a cluster."},
            {"kind": "project", "title": "Capstone: Autoscaling, Observability & Cluster Troubleshooting",
             "ref": "k8s-autoscaling-observability-capstone", "est": 360,
             "description": "SRE capstone — autoscale, observe, and debug a cluster under load."},
            {"kind": "certification", "title": "Earn it: CKA certification track",
             "ref": "cka", "est": 240,
             "description": "Objective-mapped CKA labs plus the timed mock exam."},
            {"kind": "milestone", "title": "Milestone: CKA-ready Kubernetes SRE",
             "est": None,
             "description": "You can operate, scale, and troubleshoot production Kubernetes and passed the CKA mock exam."},
        ],
    },
    {
        "slug": "devsecops-engineer-supply-chain",
        "title": "DevSecOps Engineer → Secure Supply Chain",
        "role_label": "DevSecOps Engineer",
        "level": "advanced",
        "primary_tech": "devsecops-supplychain",
        "description": (
            "Own software supply-chain security. Learn DevSecOps, ramp through CVE "
            "scanning → image signing → secret scanning, and prove it with "
            "an end-to-end secure-SDLC capstone."
        ),
        "steps": [
            {"kind": "tutorial_course", "title": "Learn the discipline: DevSecOps Zero-to-Hero",
             "ref": "devsecops-zero-hero", "est": 540,
             "description": "Shift security left: scanning, SBOMs, signing, provenance, and runtime detection."},
            {"kind": "scenarios", "title": "Supply-chain labs: CVE → unsigned image → secret scanning",
             "refs": ["dso-base-image-cve-triage-upgrade",
                      "dso-signed-image-admission-policy",
                      "dso-secret-scan-gate-allowlist"], "est": 150,
             "description": "Supply-chain labs from triaging a base-image CVE, to enforcing signed images, to a secret-scan gate that fails on real keys."},
            {"kind": "project", "title": "Fix a critical CVE before it ships",
             "ref": "devsecops-fix-critical-cve", "est": 180,
             "description": "Catch and remediate a critical vulnerability in the pipeline."},
            {"kind": "project", "title": "Sign and verify images with Cosign",
             "ref": "devsecops-cosign-sign-verify", "est": 180,
             "description": "Add cryptographic signing and verification to your image supply chain."},
            {"kind": "project", "title": "Capstone: Secure Supply Chain — Scan, Sign, and Enforce",
             "ref": "capstone-secure-sdlc-supply-chain", "est": 360,
             "description": "End-to-end capstone: scan, sign, generate provenance, and enforce policy in a real pipeline."},
            {"kind": "milestone", "title": "Milestone: Supply-Chain-Ready DevSecOps Engineer",
             "est": None,
             "description": "You can secure a software supply chain end-to-end: scan, sign, attest, and enforce."},
        ],
    },
    {
        "slug": "sre-incident-responder",
        "title": "SRE / Incident Responder",
        "role_label": "Site Reliability Engineer",
        "level": "advanced",
        "primary_tech": "prometheus",
        "description": (
            "Keep production up and respond to incidents like an SRE. Learn "
            "Prometheus & Grafana observability, ramp through scrape → alerts → "
            "remote-write, survive a Black-Friday incident capstone, and run a live "
            "incident with the Incident Director."
        ),
        "steps": [
            {"kind": "tutorial_course", "title": "Learn observability: Prometheus & Grafana Zero-to-Hero",
             "ref": "prometheus-grafana-zero-hero", "est": 540,
             "description": "Metrics, PromQL, dashboards, and alerting — the SRE observability stack."},
            {"kind": "scenarios", "title": "Observability labs: scrape → alerts",
             "refs": ["prom-scrape-port-down",
                      "prom-alert-never-fires"], "est": 100,
             "description": "Difficulty-ordered Prometheus labs from first scrape to a working alert."},
            {"kind": "project", "title": "Build your first Grafana dashboard",
             "ref": "grafana-first-dashboard", "est": 120,
             "description": "Connect a datasource and build a real dashboard from scratch."},
            {"kind": "project", "title": "Capstone: Black Friday Incident — Survive the Traffic",
             "ref": "capstone-black-friday-sre-incident", "est": 360,
             "description": "SRE capstone: keep the store up through a Black-Friday traffic surge."},
            {"kind": "project", "title": "SRE Capstone: Reliability, Load Testing & Incident Response",
             "ref": "devops-sre-capstone", "est": 360,
             "description": "Define SLOs, load-test to failure, and run the incident to resolution."},
            {"kind": "milestone", "title": "Milestone: Run a live incident with the Incident Director",
             "est": None,
             "description": "Lead a live, timed incident in the multiplayer War-Room / Incident Director and produce a postmortem."},
        ],
    },
    {
        "slug": "aws-cloud-beginner",
        "title": "AWS Cloud Beginner",
        "role_label": "Junior Cloud Engineer",
        "level": "beginner",
        "primary_tech": "aws",
        "description": (
            "Start from zero AWS. Learn the core platform, then ramp through "
            "EC2 → S3 → IAM labs and a second wave of VPC and security groups "
            "before you call yourself cloud-ready."
        ),
        "steps": [
            {"kind": "tutorial_course", "title": "Learn the platform: AWS Cloud Zero-to-Hero",
             "ref": "aws-cloud-zero-hero", "est": 540,
             "description": "Core AWS: EC2, S3, VPC networking, and IAM — the foundation every cloud role builds on."},
            {"kind": "scenarios", "title": "Warm-up labs: EC2 → S3 → IAM",
             "refs": ["aws-ec2-status-check-impaired",
                      "aws-s3-public-site-denied",
                      "aws-iam-explicit-deny"], "est": 120,
             "description": "Difficulty-ordered starter labs — launch compute, store objects, and operate IAM."},
            {"kind": "scenarios", "title": "Level up: VPC & security groups",
             "refs": ["aws-vpc-nat-egress",
                      "aws-rds-private-unreachable"], "est": 80,
             "description": "Restore private-subnet egress and grant narrow security-group access to a private database."},
            {"kind": "scenarios", "title": "Keep going: Lambda troubleshooting",
             "refs": ["aws-lambda-timeout-permission"], "est": 45,
             "description": "Repair a serverless function that fails on timeout and permissions."},
            {"kind": "milestone", "title": "Milestone: AWS Cloud Beginner",
             "est": None,
             "description": "You can navigate core AWS services — compute, storage, identity, and networking."},
        ],
    },
    {
        "slug": "python-devops-beginner",
        "title": "Python Beginner",
        "role_label": "Junior Python Developer",
        "level": "beginner",
        "primary_tech": "python",
        "description": (
            "Go from zero Python to a job-ready junior. Learn the DevOps-flavored "
            "Python course, ramp through venv → files → HTTP API labs, then "
            "level up with testing, logging, and exceptions."
        ),
        "steps": [
            {"kind": "tutorial_course", "title": "Learn the language: Python DevOps Zero-to-Hero",
             "ref": "python-devops-zero-hero", "est": 540,
             "description": "Python for operators and builders: environments, scripts, APIs, and packaging."},
            {"kind": "scenarios", "title": "Warm-up labs: venv → files → HTTP API",
             "refs": ["academy-python-001-learn-venv",
                      "academy-python-002-build-files",
                      "academy-python-003-operate-http-api"], "est": 120,
             "description": "Difficulty-ordered starter labs — virtualenvs, file I/O, and a small HTTP API."},
            {"kind": "scenarios", "title": "Level up: testing, logging & exceptions",
             "refs": ["academy-python-004-troubleshoot-testing",
                      "academy-python-005-production-logging",
                      "academy-python-006-security-exceptions"], "est": 120,
             "description": "Prove behavior with tests, log like production, and handle failures safely."},
            {"kind": "project", "title": "Build a real CLI from scratch",
             "ref": "python-cli-fundamentals", "est": 180,
             "description": "Guided project: ship a small Python CLI with arguments, errors, and usable output."},
            {"kind": "milestone", "title": "Milestone: Python Beginner",
             "est": None,
             "description": "You can set up environments, write scripts and small APIs, and ship a basic Python CLI."},
        ],
    },
    {
        "slug": "docker-containers-beginner",
        "title": "Docker Beginner",
        "role_label": "Junior Container Engineer",
        "level": "beginner",
        "primary_tech": "docker",
        "description": (
            "Learn containers from first principles. Work through Docker "
            "Zero-to-Hero, ramp images → Dockerfile → Compose, then harden with "
            "volumes, networks, and healthchecks."
        ),
        "steps": [
            {"kind": "tutorial_course", "title": "Learn containers: Docker Zero-to-Hero",
             "ref": "docker-containers-zero-hero", "est": 540,
             "description": "Images, containers, Dockerfiles, volumes, networking, and Compose."},
            {"kind": "scenarios", "title": "Warm-up labs: images → Dockerfile → Compose",
             "refs": ["dock-build-cache-layer-order",
                      "dock-build-fails-dockerignore",
                      "dock-compose-depends-on-ordering"], "est": 120,
             "description": "Difficulty-ordered starter labs — layers, building images, and multi-service Compose."},
            {"kind": "scenarios", "title": "Level up: volumes, networks & healthchecks",
             "refs": ["dock-volume-permission-denied",
                      "dock-network-dns-isolation",
                      "dock-healthcheck-unhealthy"], "est": 120,
             "description": "Persist data, wire networks, and keep containers honest with healthchecks."},
            {"kind": "project", "title": "Ship your first containerized app",
             "ref": "docker-fundamentals", "est": 180,
             "description": "Guided project: containerize an app end-to-end with a sensible image and run story."},
            {"kind": "milestone", "title": "Milestone: Docker Beginner",
             "est": None,
             "description": "You can build images, run Compose stacks, and troubleshoot common container failures."},
        ],
    },
    {
        "slug": "security-hardening-beginner",
        "title": "Security Beginner",
        "role_label": "Junior Security Engineer",
        "level": "beginner",
        "primary_tech": "security",
        "description": (
            "Build security fundamentals hands-on. Learn cybersecurity basics, "
            "ramp SSH hardening → firewall → TLS, then level up with secrets, "
            "audit, and IAM before a first hardened-host project."
        ),
        "steps": [
            {"kind": "tutorial_course", "title": "Learn the discipline: Cybersecurity Zero-to-Hero",
             "ref": "cybersecurity-zero-hero", "est": 540,
             "description": "Core security mindset: hardening, network controls, TLS, secrets, and least privilege."},
            {"kind": "scenarios", "title": "Warm-up labs: SSH → firewall → TLS",
             "refs": ["sec-sshd-config-hardening",
                      "sec-firewall-default-deny-ipv6",
                      "sec-tls-config-hardening"], "est": 120,
             "description": "Difficulty-ordered starter labs — lock down SSH, build a firewall, and operate TLS."},
            {"kind": "scenarios", "title": "Level up: secrets, audit & IAM",
             "refs": ["sec-secrets-in-history-response",
                      "sec-auditd-tamper-evidence",
                      "sec-iam-least-privilege-audit"], "est": 120,
             "description": "Find leaked secrets, read audit trails, and tighten identity."},
            {"kind": "project", "title": "Harden a host from zero",
             "ref": "security-fundamentals", "est": 180,
             "description": "Guided project: apply baseline hardening to a real host-shaped environment."},
            {"kind": "milestone", "title": "Milestone: Security Beginner",
             "est": None,
             "description": "You can harden SSH, firewalls, and TLS and reason about secrets and least privilege."},
        ],
    },
    {
        "slug": "ai-data-beginner",
        "title": "AI & Data Beginner",
        "role_label": "Junior AI / Data Practitioner",
        "level": "beginner",
        "primary_tech": "ai-ml",
        "description": (
            "Start the AI and data path. Learn AI infrastructure fundamentals, "
            "work a dataset lab plus a data-cleaning lab, then level up with "
            "features, training, joins, and groupbys."
        ),
        "steps": [
            {"kind": "tutorial_course", "title": "Learn the stack: AI Infrastructure Zero-to-Hero",
             "ref": "ai-infrastructure-zero-hero", "est": 540,
             "description": "How models, datasets, and serving pieces fit together in a practical AI stack."},
            {"kind": "tutorial_course", "title": "Learn the craft: Data Science Zero-to-Hero",
             "ref": "data-science-zero-hero", "est": 540,
             "description": "Cleaning, joins, aggregations, and the everyday data workflow beside the model path."},
            {"kind": "scenarios", "title": "Warm-up labs: dataset + data cleaning",
             "refs": ["academy-ai-ml-001-learn-dataset",
                      "academy-data-science-001-learn-cleaning"], "est": 90,
             "description": "First hands-on: load and understand a dataset, then clean real messy data."},
            {"kind": "scenarios", "title": "Level up: features, training, joins & groupby",
             "refs": ["ml-feature-scale",
                      "ml-nan-loss",
                      "academy-data-science-002-build-joins",
                      "academy-data-science-003-operate-groupby"], "est": 150,
             "description": "Build features, run a training loop, and practice joins/groupbys on tabular data."},
            {"kind": "scenarios", "title": "Build it: the FixItLab support assistant",
             "refs": ["supportbot-01-ingest-knowledge-base",
                      "supportbot-02-chunk-by-section",
                      "supportbot-03-rank-with-bm25",
                      "supportbot-05-grounded-prompt",
                      "supportbot-06-validated-tools",
                      "supportbot-07-agent-loop"], "est": 180,
             "description": "One multi-file LLM project: ingest and retrieve company knowledge, ground the answers and give an agent safe tools."},
            {"kind": "milestone", "title": "Milestone: AI & Data Beginner",
             "est": None,
             "description": "You can load datasets, clean tabular data, build basic features, and follow a simple training path."},
        ],
    },
    {
        "slug": "azure-cloud-administrator",
        "title": "Azure Cloud Administrator",
        "role_label": "Junior Azure Admin",
        "level": "beginner",
        "primary_tech": "azure",
        "description": (
            "Operate Azure like a day-one cloud admin: VMs, disks, networking, "
            "and identity — then prove it with hands-on labs and a guided "
            "project before the Azure Administrator Associate track."
        ),
        "steps": [
            {"kind": "tutorial_course", "title": "Learn the platform: Azure Cloud Zero-to-Hero",
             "ref": "azure-cloud-zero-hero", "est": 540,
             "description": "Core Azure: subscriptions, resource groups, VNets, VMs, storage, and IAM."},
            {"kind": "scenarios", "title": "Warm-up labs: VMs → disks → NSG",
             "refs": ["az-vm-deallocate-billing",
                      "azure-attach-managed-disk",
                      "az-nsg-priority-ssh"], "est": 120,
             "description": "Difficulty-ordered starter labs across compute, disks, and network security groups."},
            {"kind": "scenarios", "title": "Level up: VNet & identity",
             "refs": ["az-peering-udr-blackhole",
                      "az-rbac-least-privilege"], "est": 80,
             "description": "Troubleshoot VNet peering and routing, and fix RBAC scope with least privilege."},
            {"kind": "project", "title": "Build a secure VNet baseline",
             "ref": "azure-secure-vnet-baseline", "est": 180,
             "description": "Guided project: stand up a small, correctly networked Azure environment."},
            {"kind": "certification", "title": "Earn it: Azure Administrator Associate",
             "ref": "azure-administrator-associate", "est": 180,
             "description": "Run the objective-mapped Azure Admin labs and take the timed mock exam."},
            {"kind": "milestone", "title": "Milestone: Azure Cloud Administrator",
             "est": None,
             "description": "You can provision and operate core Azure resources with baseline security controls."},
        ],
    },
    {
        "slug": "gcp-cloud-operator",
        "title": "GCP Cloud Operator",
        "role_label": "Junior GCP Operator",
        "level": "beginner",
        "primary_tech": "gcp",
        "description": (
            "Run Google Cloud day-to-day: Compute Engine, disks, VPC, and IAM — "
            "with labs that force real operator muscle memory, then certify."
        ),
        "steps": [
            {"kind": "tutorial_course", "title": "Learn the platform: GCP Cloud Zero-to-Hero",
             "ref": "gcp-cloud-zero-hero", "est": 540,
             "description": "Core GCP: projects, IAM, VPC, GCE, and Cloud Storage."},
            {"kind": "scenarios", "title": "Warm-up labs: GCE → disks → VPC",
             "refs": ["gcp-instance-undersized-resize",
                      "gcp-attach-persistent-disk",
                      "gcp-private-vm-nat-egress"], "est": 120,
             "description": "Difficulty-ordered starter labs across compute, disks, and VPC networking."},
            {"kind": "scenarios", "title": "Level up: firewall & IAM",
             "refs": ["gcp-firewall-blocks-ssh",
                      "gcp-iam-overbroad-service-account"], "est": 80,
             "description": "Fix a firewall rule that blocks SSH and replace an over-broad service-account role."},
            {"kind": "project", "title": "Build a VPC + GKE foundation",
             "ref": "gcp-vpc-gke-foundation", "est": 180,
             "description": "Guided project: deploy and operate a small GCP networking/compute foundation."},
            {"kind": "certification", "title": "Earn it: Associate Cloud Engineer",
             "ref": "gcp-associate-cloud-engineer", "est": 180,
             "description": "Run the objective-mapped GCP ACE labs and take the timed mock exam."},
            {"kind": "milestone", "title": "Milestone: GCP Cloud Operator",
             "est": None,
             "description": "You can operate core GCP networking, compute, and identity with confidence."},
        ],
    },
    {
        "slug": "forward-deployed-engineer",
        "title": "Forward Deployed Engineer",
        "role_label": "Forward Deployed Engineer",
        "level": "intermediate",
        "primary_tech": "fde",
        "description": (
            "Deliver software inside a customer's world: discovery, scoping, architecture, integration, data, agents "
            "and evaluations, deployment, incidents and acceptance, across five invented customer engagements. "
            "Comfortable Python, SQL and Linux are assumed."
        ),
        "steps": [
            {"kind": "scenarios", "title": "Warm-up: discovery, capacity and acceptance",
             "refs": ["fde-discovery-northwind", "fde-capacity-plan-clinic", "fde-acceptance-gate-tidewater"], "est": 95,
             "description": "The three judgements every engagement starts and ends with."},
            {"kind": "project", "title": "Northwind: a support assistant people will trust",
             "ref": "fde-northwind-support-assistant", "est": 360,
             "description": "Discovery, permission-aware retrieval, agent tool controls and an evaluation gate."},
            {"kind": "project", "title": "Harbor Foods: stock data the buyers can believe",
             "ref": "fde-harbor-foods-data", "est": 360,
             "description": "Data contract, incremental load, reconciliation and a slow query."},
            {"kind": "project", "title": "Meridian Bank: single sign-on, provisioning and audit",
             "ref": "fde-meridian-bank-integration", "est": 420,
             "description": "Architecture review, token validation, user provisioning and audit controls."},
            {"kind": "project", "title": "Cascade Clinics: deploy with no internet",
             "ref": "fde-cascade-clinics-airgap", "est": 360,
             "description": "Offline bundle checks, sizing, a host install and an upgrade runbook."},
            {"kind": "project", "title": "Tidewater: rescue a failing pilot",
             "ref": "fde-tidewater-pilot-rescue", "est": 360,
             "description": "A live incident, latency diagnosis, a resilient model call and the acceptance decision."},
            {"kind": "milestone", "title": "Milestone: engagement delivered",
             "est": None,
             "description": "You have taken customer problems from first interview to an acceptance decision."},
        ],
    },
    {
        "slug": "cybersecurity-engineer",
        "title": "Cybersecurity Engineer",
        "role_label": "Cybersecurity Engineer",
        "level": "intermediate",
        "primary_tech": "cybersecurity",
        "description": (
            "Harden, detect, respond, test and design on one modelled company estate. Every target, log and alert lives "
            "inside the app. Basic networking and Linux are assumed."
        ),
        "steps": [
            {"kind": "scenarios", "title": "Warm-up: exposure, access and alerts",
             "refs": ["cyr-exposure-map", "cyr-iam-access-review", "cyr-alert-triage"], "est": 90,
             "description": "See what is exposed, who can get in and which alert matters."},
            {"kind": "project", "title": "Know the estate and close the easy doors",
             "ref": "cyr-baseline-hardening", "est": 240,
             "description": "Exposure, access review, workstation hardening and vulnerability triage."},
            {"kind": "project", "title": "Detect, hunt and automate",
             "ref": "cyr-detect-and-hunt", "est": 360,
             "description": "Triage, DNS tunnelling, detection rules, intelligence hunting and a response playbook."},
            {"kind": "project", "title": "Incident: from persistence to recovery",
             "ref": "cyr-incident-response", "est": 360,
             "description": "Malware triage, persistence, ransomware containment and a forensic timeline."},
            {"kind": "project", "title": "Test your own application, then fix what you found",
             "ref": "cyr-attack-and-defend", "est": 360,
             "description": "API testing, a scoped engagement, a compromised container and exposed cloud storage."},
            {"kind": "project", "title": "Design, build and prove security",
             "ref": "cyr-secure-by-design", "est": 360,
             "description": "Threat modelling, pipeline gates, least privilege and control evidence."},
            {"kind": "milestone", "title": "Milestone: incident handled end to end",
             "est": None,
             "description": "You have hardened, detected, contained, tested and reported on one estate."},
        ],
    },
    {
        "slug": "nvidia-gpu-operations",
        "title": "NVIDIA GPU Node Operations",
        "role_label": "NVIDIA GPU Operations Engineer",
        "level": "intermediate",
        "primary_tech": "gpu",
        "description": (
            "Run NVIDIA data-centre GPU nodes: driver and CUDA lifecycle, health checks, Xid triage, firmware and performance. All labs use a modelled node; no real GPU is involved."
        ),
        "steps": [
            {"kind": "tutorial_course", "title": "Learn the fundamentals: NVIDIA GPU course",
             "ref": "gpu-nvidia-zero-hero", "est": 300,
             "description": "Drivers, CUDA, nvidia-smi, containers, MIG and troubleshooting."},
            {"kind": "scenarios", "title": "First faults: driver, persistence and containers",
             "refs": ["gpu-nvidia-smi-driver-not-loaded",
                      "gpu-persistence-mode-off",
                      "gn-docker-nvidia-runtime"], "est": 60,
             "description": "Get nvidia-smi and GPU containers working."},
            {"kind": "scenarios", "title": "Driver lifecycle: install, upgrade, roll back and repair",
             "refs": ["nv-secure-boot-install",
                      "nv-driver-upgrade",
                      "nv-driver-rollback",
                      "nv-dkms-kernel-update",
                      "nv-apt-broken-upgrade"], "est": 150,
             "description": "Includes Secure Boot key enrolment and a half-finished package upgrade."},
            {"kind": "project", "title": "Project: NVIDIA driver lifecycle on a Kubernetes node",
             "ref": "nvidia-driver-lifecycle", "est": 240,
             "description": "Upgrade, pin, roll back and remove the driver under a change plan."},
            {"kind": "scenarios", "title": "Health and hardware: Xid, DCGM and firmware",
             "refs": ["nv-xid-log-triage",
                      "nv-dcgm-diag-level3",
                      "gn-xid79-drain-cycle",
                      "nv-firmware-baseline"], "est": 150,
             "description": "Read the evidence, drain, recover and prove the node."},
            {"kind": "scenarios", "title": "Performance: profiling, bandwidth and regressions",
             "refs": ["nv-dcgm-profiling-metrics",
                      "nv-dcgm-profile-runner",
                      "nv-nvbandwidth-link",
                      "nv-hpl-regression"], "est": 150,
             "description": "Run a workload, find why it is slow, fix it and measure again."},
            {"kind": "project", "title": "Project: health checks, DCGM and Xid triage",
             "ref": "nvidia-health-and-triage", "est": 240,
             "description": "Acceptance-test a node and handle its faults."},
            {"kind": "milestone", "title": "Milestone: NVIDIA GPU node operator",
             "est": None,
             "description": "You can take an NVIDIA GPU node from install to diagnosed and returned to service, on a modelled node."},
        ],
    },
    {
        "slug": "amd-rocm-operations",
        "title": "AMD Instinct and ROCm Node Operations",
        "role_label": "AMD GPU Operations Engineer",
        "level": "intermediate",
        "primary_tech": "amd",
        "description": (
            "Run AMD Instinct nodes: amdgpu and ROCm lifecycle, amd-smi, RAS errors, firmware, RCCL and performance. Read the architecture lesson from the AMD technology page first. All labs use a modelled node; no real GPU is involved."
        ),
        "steps": [
            {"kind": "scenarios", "title": "First steps: install the driver and ROCm",
             "refs": ["amd-driver-rocm-install",
                      "amd-container-devices",
                      "amd-dkms-kernel-update"], "est": 90,
             "description": "Bring up amdgpu, ROCm and container device access."},
            {"kind": "project", "title": "Project: AMD Instinct node bring-up",
             "ref": "amd-node-bring-up", "est": 240,
             "description": "Take a bare node to a validated ROCm node."},
            {"kind": "scenarios", "title": "Release lifecycle: upgrade, roll back, remove and repair",
             "refs": ["amd-rocm-upgrade",
                      "amd-rocm-rollback",
                      "amd-rocm-remove",
                      "amd-apt-broken-upgrade"], "est": 120,
             "description": "Includes a half-finished package upgrade."},
            {"kind": "project", "title": "Project: ROCm release lifecycle",
             "ref": "amd-rocm-lifecycle", "est": 240,
             "description": "Change a ROCm release with a written way back."},
            {"kind": "scenarios", "title": "Health and hardware: logs, RAS and firmware",
             "refs": ["amd-kernel-log-triage",
                      "amd-ras-uncorrectable-ecc",
                      "amd-firmware-baseline",
                      "amd-metrics-exporter-scrape"], "est": 150,
             "description": "Find the faulty part and make it visible to monitoring."},
            {"kind": "scenarios", "title": "Workloads: HIP, partitions, RCCL and regressions",
             "refs": ["amd-hip-code-object",
                      "amd-partition-cpx-nps4",
                      "amd-rvs-rccl-acceptance",
                      "amd-rccl-multinode",
                      "amd-perf-regression"], "est": 180,
             "description": "Run a workload, find why it fails or is slow, fix it and verify."},
            {"kind": "project", "title": "Project: AMD RAS incident response",
             "ref": "amd-ras-incident", "est": 180,
             "description": "Handle uncorrectable memory errors from alert to return to service."},
            {"kind": "milestone", "title": "Milestone: AMD Instinct node operator",
             "est": None,
             "description": "You can take an AMD Instinct node from install to diagnosed and returned to service, on a modelled node."},
        ],
    },
]


class Command(BaseCommand):
    help = "Seed named role-based Learning Journeys that bundle existing content."

    def handle(self, *args, **options):
        created_j = updated_j = 0
        total_steps = 0

        for spec in JOURNEYS:
            # One short transaction each: the app stays usable while content updates.
            with transaction.atomic():
                tech = None
                tech_slug = spec.get("primary_tech")
                if tech_slug:
                    tech = Technology.objects.filter(slug=tech_slug).first()
                    if tech is None:
                        self.stderr.write(self.style.WARNING(
                            f"  primary_tech {tech_slug!r} not found for {spec['slug']} — leaving null"
                        ))

                journey, created = LearningJourney.objects.update_or_create(
                    slug=spec["slug"],
                    defaults={
                        "title": spec["title"],
                        "role_label": spec.get("role_label", ""),
                        "description": spec.get("description", ""),
                        "level": spec.get("level", "beginner"),
                        "primary_technology": tech,
                        "order": JOURNEYS.index(spec),
                        "is_active": True,
                    },
                )
                if created:
                    created_j += 1
                else:
                    updated_j += 1

                # Rebuild steps deterministically so re-seeding converges.
                journey.steps.all().delete()
                for i, step in enumerate(spec["steps"]):
                    JourneyStep.objects.create(
                        journey=journey,
                        order=i,
                        kind=step["kind"],
                        title=step["title"],
                        description=step.get("description", ""),
                        ref_slug=step.get("ref", ""),
                        # Belt and braces: a ref that was later retired is repointed
                        # (or dropped) here instead of reaching an unstartable lab.
                        ref_slugs=repoint(step.get("refs", [])),
                        est_minutes=step.get("est"),
                    )
                    total_steps += 1

                self.stdout.write(
                    f"  {'Created' if created else 'Updated'}: {journey.title} "
                    f"({journey.steps.count()} steps)"
                )

        self.stdout.write(self.style.SUCCESS(
            f"Learning journeys seeded: {created_j} created, {updated_j} updated, "
            f"{total_steps} steps total."
        ))
