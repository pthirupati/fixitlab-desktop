#!/usr/bin/env python3
"""Count scenarios per technology from scenarios/<tech>/<slug>/scenario.yaml.

Reports actual vs. target, duplicate slugs/titles, and schema defects
(docs/scenario-schema.md: title, slug, technology, description, >=2 objectives,
>=3 hints with non-decreasing cost). Targets come from the master scope; a
technology with no entry is reported as "unspecified", never given an invented one.

Usage: backend/.venv/bin/python scripts/scenario_inventory.py [--markdown OUT.md]
"""
import argparse
import collections
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCEN = ROOT / "scenarios"

# directory name -> (display name, target). None target = not supplied.
TARGETS = {
    "prompt-engineering": ("Prompt Engineering & AI Mastery", 150),
    "linux": ("Linux Administration", 126),
    "networking": ("Networking", 108),
    "vmware": ("VMware vSphere", 150),
    "database": ("Database Administration", 144),
    "docker": ("Docker & Containers", 137),
    "mysql": ("MySQL", 150),
    "ansible": ("Ansible Automation", 100),
    "ai-infra": ("AI Infrastructure Engineering", 195),
    "kubernetes": ("Kubernetes", 97),
    "baremetal": ("Bare Metal & IPMI", 150),
    "gpu": ("NVIDIA GPU & CUDA", 172),
    "java": ("Java Development", 150),
    "javascript": ("JavaScript Development", 150),
    "python": ("Python Development", 111),
    "html": ("HTML & Web Servers", 150),
    "nodejs": ("Node.js Development", 150),
    "postgresql": ("PostgreSQL", 150),
    "react": ("React Development", 150),
    "sqlite": ("SQLite", 150),
    "shell-script": ("Shell Scripting", 149),
    "devops": ("DevOps", 148),
    "security": ("Security", 109),
    "grafana": ("Grafana Observability", 150),
    "terraform": ("Terraform & IaC", 133),
    "prometheus": ("Prometheus Monitoring", 150),
    "windows": ("Windows Server", 151),
    "nmap": ("Nmap Network Scanning", 150),
    "wireshark": ("Wireshark Packet Analysis", 150),
    "data-science": ("Data Science & Analytics", 150),
    "ai-ml": ("AI / ML / LLM & Agents", 151),
    "aws": ("AWS Cloud", 383),
    "gitops": ("GitOps", 146),
    "devsecops-supplychain": ("DevSecOps Supply Chain", 150),
    "opentelemetry": ("OpenTelemetry", 150),
    "service-mesh": ("Service Mesh", 144),
    "commvault": ("Commvault Backup & Recovery", 150),
    "netapp": ("NetApp ONTAP Storage", 150),
    "dellemc": ("Dell EMC Unisphere / PowerMax", 150),
    "datacenter": ("Physical Data Center (DCIM)", 150),
    "soc": ("SOC / SIEM Analyst", 150),
    "azure": ("Microsoft Azure", 123),
    "gcp": ("Google Cloud Platform", 122),
    "fde": ("Forward Deployed Engineering", 20),
    "cybersecurity": ("Cybersecurity", 19),
    "openstack": ("OpenStack", 151),
    "peoplesoft": ("Oracle PeopleSoft", None),
}


def load(path):
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None, None
    except Exception as exc:  # report, don't hide
        return None, f"{type(exc).__name__}: {str(exc)[:80]}"


def defects(d):
    out = []
    for f in ("title", "slug", "technology", "description"):
        if not str(d.get(f) or "").strip():
            out.append(f"missing {f}")
    if len(d.get("objectives") or []) < 2:
        out.append("<2 objectives")
    hints = d.get("hints") or []
    if len(hints) < 3:
        out.append("<3 hints")
    else:
        costs = [h.get("cost", 0) if isinstance(h, dict) else 0 for h in hints]
        if costs != sorted(costs):
            out.append("hint cost decreases")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--markdown")
    args = ap.parse_args()

    rows, unknown_dirs = [], []
    for tech_dir in sorted(p for p in SCEN.iterdir() if p.is_dir()):
        key = tech_dir.name
        files = sorted(tech_dir.glob("*/scenario.yaml"))
        if key not in TARGETS:
            unknown_dirs.append((key, len(files)))
            continue
        slugs, titles, bad, unparsable, retired = collections.Counter(), collections.Counter(), 0, 0, 0
        for f in files:
            d, err = load(f)
            if d is None:
                unparsable += 1
                continue
            if d.get("is_active") is False:
                retired += 1  # kept on disk (ids/progress preserved) but cannot be started
                continue
            slugs[d.get("slug") or f.parent.name] += 1
            titles[(d.get("title") or "").strip().lower()] += 1
            if defects(d):
                bad += 1
        name, target = TARGETS[key]
        rows.append(dict(
            key=key, name=name, target=target, actual=len(files) - retired - unparsable, retired=retired,
            unique_slugs=len(slugs), unique_titles=len([t for t in titles if t]),
            dup_slugs=sum(1 for c in slugs.values() if c > 1),
            schema_defects=bad, unparsable=unparsable,
        ))

    lines = ["| # | Technology | Dir | Target | Active | Retired | Unique titles | Dup slugs | Schema defects | Unparsable | Gap |",
             "|--:|---|---|--:|--:|--:|--:|--:|--:|--:|--:|"]
    for i, r in enumerate(rows, 1):
        gap = "unspecified" if r["target"] is None else str(max(r["target"] - r["unique_titles"], 0))
        tgt = "unspecified" if r["target"] is None else r["target"]
        lines.append(f"| {i} | {r['name']} | `{r['key']}` | {tgt} | {r['actual']} | {r['retired']} | {r['unique_titles']} | "
                     f"{r['dup_slugs']} | {r['schema_defects']} | {r['unparsable']} | {gap} |")
    missing_dirs = [k for k in TARGETS if not (SCEN / k).is_dir()]
    lines.append("")
    lines.append(f"Technologies with no scenario directory: {missing_dirs or 'none'}")
    lines.append(f"Scenario directories outside the 45-category scope: {unknown_dirs or 'none'}")
    text = "\n".join(lines)
    print(text)
    if args.markdown:
        pathlib.Path(args.markdown).write_text(
            "# Technology scenario audit\n\nGenerated by `scripts/scenario_inventory.py` from "
            "`scenarios/*/*/scenario.yaml` (filesystem source). Counts are files on disk; "
            "Active excludes `is_active: false` (retired, kept on disk); unique titles de-duplicates by case-insensitive title. This does NOT prove a "
            "scenario is runnable or correctly graded.\n\n" + text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
