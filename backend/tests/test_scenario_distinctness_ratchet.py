"""Ratchet: distinct ACTIVE scenario titles per technology must not fall below the audited baseline.

File counts overstate content: e.g. scenarios/commvault has 150 scenario.yaml files but only 11
distinct titles (10 topic templates cloned with a numeric suffix). docs/technology-scenario-audit.md
records the audit. These floors are the 2026-10-22 measurements (commvault and netapp: 149 template clones each retired, 7-10 real labs added; vmware: 100 academy clones and 4 duplicates retired, 7 labs rebuilt, 7 more retired; terraform: 99 academy clones retired, 14 labs graded on workspace state, 3 of them new; devops and gitops: 99 + 124 academy clones retired, 9 DevOps and 8 GitOps labs graded on the CI/CD engine, 5 + 2 of them new); security and devsecops-supplychain (2026-10-26): 146 + 150 of 300 active scenarios retired (119 whose grader probes an unrelated service or a file the simulator never models, 38 + 19 graded by a planted marker, 28 unsolvable or fail-open, 27 exact numbered duplicates; the 4 kept genuinely probe the service in their title), 12 sec-* labs (vulnerable-code remediation graded by hidden attack and legitimate-use cases in the coding sandbox, TLS, CSP/headers, IAM, secrets-in-history) and 12 dso-* labs (CI gates on a modelled pipeline with stub scanners) added; linux, rhel-linux and shell-script (2026-10-26): 375 of 491 active scenarios retired (mismatched, marker-gameable, fail-open, unsolvable or vacuous graders), 14 lx-* labs graded on host state and 10 sh-* labs graded by running the learner's script added; baremetal, gitops, prometheus and grafana (2026-10-26, grader cheat probe): 69 active labs retired because their planted file is a placeholder and `echo FIXED-OK >> file` passes them; gpu and ai-infra: 334 clones retired (66+49 gameable by a FIXED-OK marker, 133 whose grader ignores the title, 86 exact duplicates), 12 gn-* and 10 inf-* labs graded on a modelled GPU node; database (2026-10-26, wave 2): 51 service-health clones retired (every one validated only `systemctl is-active <service>`; floor lowered 62 -> 24 on that retirement reason), 13 database-* cross-engine labs added; mysql and postgresql gained 14 admin labs each on the dialect layer (25 -> 39), sqlite gained 8 (116 -> 124); fde (2026-12-28): 20 labs over five customer engagements; cybersecurity (2026-12-28): 19 labs on one simulated estate; raise them as real scenarios replace
clones, never lower them. Run scripts/scenario_inventory.py to see the current table.
"""
from pathlib import Path

import yaml
from django.conf import settings
from django.test import SimpleTestCase

SCENARIOS_DIR = Path(settings.BASE_DIR).parent / "scenarios"

# technology dir -> minimum distinct (case-insensitive) titles, raised to the 2026-12-30 measurements. History: measured 2026-10-22; java lowered 60 -> 10 on 2026-10-26 (the 50 non-academy java labs were graded by a planted FIXED-OK marker on a placeholder file and were retired; the 10 titles left are the academy coding labs);docker, terraform, kubernetes, baremetal, grafana and prometheus lowered 2026-10-26 after 234 leftover legacy labs were retired (forgeable, title-independent or duplicate graders; only the graded labs plus 6 engine-state labs remain)
FLOORS = {
    "ai-infra": 205,
    "ai-ml": 182,
    "amd": 27,
    "ansible": 189,
    "aws": 462,
    "azure": 178,
    "baremetal": 179,
    "commvault": 180,
    "cybersecurity": 21,
    "data-science": 150,
    "database": 173,
    "datacenter": 206,
    "dellemc": 183,
    "devops": 184,
    "devsecops-supplychain": 175,
    "docker": 187,
    "fde": 20,
    "gcp": 184,
    "git": 8,
    "messaging": 4,
    "web-tls": 4,
    "hpc": 4,
    "storage-open": 4,
    "detection": 4,
    "policy": 4,
    "identity": 4,
    "cilium": 3,
    "cluster-addons": 4,
    "openshift": 4,
    "ci": 4,
    "gitops": 172,
    "gpu": 199,
    "grafana": 176,
    "html": 150,
    "java": 150,
    "javascript": 150,
    "kubernetes": 230,
    "linux": 251,
    "mysql": 174,
    "netapp": 190,
    "redis": 8,
    "networking": 205,
    "nmap": 164,
    "nodejs": 150,
    "openstack": 179,
    "opentelemetry": 165,
    "peoplesoft": 175,
    "postgresql": 174,
    "prometheus": 186,
    "prompt-engineering": 157,
    "python": 150,
    "react": 150,
    "rhel-linux": 161,
    "security": 179,
    "service-mesh": 164,
    "shell-script": 180,
    "soc": 174,
    "sqlite": 168,
    "terraform": 145,
    "vmware": 155,
    "windows": 181,
    "wireshark": 155,
}


def _titles_and_slugs(tech: str):
    titles, slugs = set(), []
    for f in (SCENARIOS_DIR / tech).glob("*/scenario.yaml"):
        data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        if data.get("is_active") is False:
            continue  # retired: kept on disk, cannot be started, does not count as content
        titles.add(str(data.get("title") or "").strip().lower())
        slugs.append(data.get("slug") or f.parent.name)
    titles.discard("")
    return titles, slugs


class ScenarioDistinctnessRatchet(SimpleTestCase):
    def test_every_scope_technology_has_a_scenario_directory(self):
        missing = [t for t in FLOORS if not (SCENARIOS_DIR / t).is_dir()]
        self.assertEqual(missing, [])

    def test_distinct_titles_do_not_regress(self):
        regressions = {}
        for tech, floor in FLOORS.items():
            titles, _ = _titles_and_slugs(tech)
            if len(titles) < floor:
                regressions[tech] = (len(titles), floor)
        self.assertEqual(regressions, {}, "distinct titles fell below audited floor (actual, floor)")

    def test_slugs_are_unique_within_a_technology(self):
        dupes = {}
        for tech in FLOORS:
            _, slugs = _titles_and_slugs(tech)
            d = sorted({s for s in slugs if slugs.count(s) > 1})
            if d:
                dupes[tech] = d[:5]
        self.assertEqual(dupes, {})
