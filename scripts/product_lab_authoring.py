#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Write scenario.yaml + check.sh for the product terminal labs (backend/apps/labs/tracks/prod_*.py) from the lab registry.

Same document as scripts/linux_lab_authoring.py builds for the Linux labs; this only describes the technologies.

    backend/.venv/bin/python scripts/product_lab_authoring.py
"""
from __future__ import annotations

import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

import linux_lab_authoring as base  # noqa: E402

# technology -> (host description, linked course or "" where there is none)
TECHS = {
    "ai-infra": ("AI platform operations host", "gpu-nvidia-zero-hero"), "ai-ml": ("ML engineering host", "ai-infrastructure-zero-hero"),
    "amd": ("GPU operations host", "gpu-nvidia-zero-hero"), "aws": ("cloud operations host", "aws-cloud-zero-hero"),
    "azure": ("cloud operations host", "azure-cloud-zero-hero"), "baremetal": ("provisioning host", "bare-metal-datacenter-zero-hero"),
    "commvault": ("backup operations host", ""), "dellemc": ("storage operations host", ""), "gcp": ("cloud operations host", "gcp-cloud-zero-hero"),
    "gpu": ("GPU operations host", "gpu-nvidia-zero-hero"), "linux": ("RHEL 9 host", "linux-zero-hero"), "netapp": ("storage operations host", ""),
    "networking": ("network operations host", "tcpip-networking-zero-hero"), "openstack": ("cloud operations host", ""),
    "rhel-linux": ("RHEL 9 host", "rhel-linux-zero-hero"), "terraform": ("build host with Terraform", "terraform-iac-zero-hero"),
    "vmware": ("virtualisation operations host", "vmware-vsphere-zero-hero"),
}
GENERIC = "on the live state of the host (parsed unit files, permissions, disk accounting, firewall zones, labels ...)"


def build(lab) -> dict:
    host, tutorial = TECHS[lab.tech]
    base.TECH_BASE[lab.tech] = {"os": f"FixitLab {host}", "pre": ["bash"], "tutorial": tutorial, "prereq": "Basic Linux command-line literacy"}
    doc = base.build(lab)
    doc["tags"] = [*doc["tags"], "terminal-lab"]  # LabRunner keeps the terminal as the primary surface
    graded = "on the configuration files and what they say" if lab.tech == "terraform" else "on the state of the product's own objects"
    doc["description"] = doc["description"].replace(GENERIC, graded)
    if not tutorial:
        del doc["linked_tutorial"], doc["solution"]["reference_docs"]
    return doc


def main() -> int:
    import django
    django.setup()
    from apps.labs.provisioner.simulation.linux_labs import LABS
    from apps.labs.tracks.product_kit import OWN
    for slug in sorted(OWN):
        lab = LABS[slug]
        folder = ROOT / "scenarios" / lab.tech / slug
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "scenario.yaml").write_text(yaml.safe_dump(build(lab), sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
        (folder / "check.sh").write_text(base.stub(lab), encoding="utf-8")
        (folder / "check.sh").chmod(0o755)
    print(f"wrote {len(OWN)} product labs")
    return len(OWN)


if __name__ == "__main__":
    main()
