#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Write scenario.yaml + check.sh for the technology track labs (backend/apps/labs/tracks/) from the lab registry.

Same document as scripts/linux_lab_authoring.py builds for the Linux labs; this only describes the extra tracks.

    backend/.venv/bin/python scripts/track_lab_authoring.py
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

# technology -> (host description, installed tools, linked course, prerequisite, what the grader reads)
TRACKS = {
    "git": {"os": "FixitLab build host with git", "pre": ["bash", "git", "sed", "grep"], "tutorial": "git-cicd-zero-hero",
            "prereq": "You have made commits and branches before",
            "graded": "on the repository itself (commits, parents, the working tree and what the server holds)"},
    "redis": {"os": "FixitLab RHEL 9 host running Redis 6.2", "pre": ["bash", "redis-server", "redis-cli", "systemctl", "journalctl"],
              "tutorial": "redis-caching-zero-hero", "prereq": "Basic Linux command-line literacy",
              "graded": "on the running Redis (its configuration and data) and on the configuration file it will read at the next start"},
    "messaging": {"os": "FixitLab operations host", "pre": ["bash"], "tutorial": "redis-caching-zero-hero", "prereq": "Basic Linux command-line literacy",
              "graded": "on the brokers' topics, offsets, queues, policies and permissions"},
    "web-tls": {"os": "FixitLab operations host", "pre": ["bash"], "tutorial": "linux-zero-hero", "prereq": "Basic Linux command-line literacy",
              "graded": "on the configuration the services are running with and the secrets server's state"},
    "hpc": {"os": "FixitLab operations host", "pre": ["bash"], "tutorial": "linux-zero-hero", "prereq": "Basic Linux command-line literacy",
              "graded": "on the scheduler's nodes and jobs and the fabric's ports"},
    "storage-open": {"os": "FixitLab operations host", "pre": ["bash"], "tutorial": "linux-zero-hero", "prereq": "Basic Linux command-line literacy",
              "graded": "on the cluster's and pool's state"},
    "detection": {"os": "FixitLab operations host", "pre": ["bash"], "tutorial": "linux-zero-hero", "prereq": "Basic Linux command-line literacy",
              "graded": "on the deployed rule, run over the events"},
    "policy": {"os": "FixitLab operations host", "pre": ["bash"], "tutorial": "linux-zero-hero", "prereq": "Basic Linux command-line literacy",
              "graded": "on the applied policy, evaluated against the workloads"},
    "identity": {"os": "FixitLab operations host", "pre": ["bash"], "tutorial": "linux-zero-hero", "prereq": "Basic Linux command-line literacy",
              "graded": "on the clock, keytab, directory groups and sign-in client"},
    "cilium": {"os": "FixitLab operations host", "pre": ["bash"], "tutorial": "linux-zero-hero", "prereq": "Basic Linux command-line literacy",
              "graded": "on which flows the applied network policies allow"},
    "cluster-addons": {"os": "FixitLab operations host", "pre": ["bash"], "tutorial": "linux-zero-hero", "prereq": "Basic Linux command-line literacy",
              "graded": "on the objects the add-on controllers hold"},
    "openshift": {"os": "FixitLab operations host", "pre": ["bash"], "tutorial": "linux-zero-hero", "prereq": "Basic Linux command-line literacy",
              "graded": "on the project's workload, routes and permissions"},
    "ci": {"os": "FixitLab operations host", "pre": ["bash"], "tutorial": "git-cicd-zero-hero", "prereq": "Basic Linux command-line literacy",
              "graded": "on the pipeline file and its last run"},
}
GENERIC = "on the live state of the host (parsed unit files, permissions, disk accounting, firewall zones, labels ...)"


def build(lab) -> dict:
    track = TRACKS[lab.tech]
    base.TECH_BASE[lab.tech] = {k: track[k] for k in ("os", "pre", "tutorial", "prereq")}
    doc = base.build(lab)
    doc["description"] = doc["description"].replace(GENERIC, track["graded"])
    return doc


def main() -> int:
    import django
    django.setup()
    from apps.labs.provisioner.simulation.linux_labs import LABS
    wrote = 0
    for slug, lab in LABS.items():
        if lab.tech not in TRACKS:
            continue
        folder = ROOT / "scenarios" / lab.tech / slug
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "scenario.yaml").write_text(yaml.safe_dump(build(lab), sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
        (folder / "check.sh").write_text(base.stub(lab), encoding="utf-8")
        (folder / "check.sh").chmod(0o755)
        wrote += 1
    print(f"wrote {wrote} track labs")
    return wrote


if __name__ == "__main__":
    main()
