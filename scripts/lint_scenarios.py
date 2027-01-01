#!/usr/bin/env python3
"""Lint scenario.yaml files against the Enterprise Lab content quality bar.

Scenario-scoped Lab Servers: each scenario must declare which consoles and
(optionally) lab_servers the learner uses. Learner-facing prose must not contain
banned framing words (simulation / simulator / demo / mock / fake).

Usage:
  python scripts/lint_scenarios.py
  python scripts/lint_scenarios.py --paths scenarios/commvault scenarios/soc
  python scripts/lint_scenarios.py --strict-heroes   # exit 1 on any hero failure
  python scripts/lint_scenarios.py --max-failures 50
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCEN = ROOT / "scenarios"

REQUIRED_TOP = ("title", "slug", "technology", "description", "objectives", "hints")
TICKET_SECTIONS = (
    "CONTEXT:",
    "ENVIRONMENT:",
    "OBJECTIVE:",
)
# The rule is about the platform describing itself as pretend. A word that is part of a name the learner must
# type (`demo-site`, `/video/demo.mp4`, `nvml-mock`) is an identifier, not a description, so a hit joined to
# another token by - _ / or . is not counted.
BANNED_LEARNER = re.compile(
    r"(?<![\w\-/.])(simulation|simulator|simulated|demo|mock|fake|practice environment)(?![\w\-/]|\.\w)",
    re.I,
)
# Wording that is the subject of the lab, not a statement about the platform. Each entry says why it is allowed:
_SAFE_PHRASES = re.compile(
    # anti-cheating advice to the learner ("do not fake your fix with a marker file")
    r"fake completion|fabricate(d)? completion|fake (your|the) (fix|solution|result)|fake it|"
    r"mock (data|marker)\b|mock (state|provider)\b|"
    # names of real products and features: AWS IAM policy simulator, the nvml-mock driver used with HAMi
    r"IAM policy simulator|and the policy simulator|mock driver|mock\)? GPUs|mock GB300 GPUs|fake GPUs|"
    # test doubles are the topic of the testing labs (write a fake clock, fake a server)
    r"fake (clock|timer|server|time)\b|fake a server|from the fake|the fake\b(?= *')|"
    # a <b> used as a fake heading is the accessibility defect being fixed
    r"fake heading|"
    # the learner's page embeds a product demo video; a forged log line is the injection payload under test
    r"demo video|title=\"Demo\"|ERROR fake|"
    # story wording: a server "installed in a hurry for a demo" is the company showing its product to someone
    r"for a demo\b|finished demo stack|last week's demo",
    re.I,
)
# Internal keys / lab_mode values are OK; we only scan learner-visible fields.
LEARNER_FIELDS = (
    "title",
    "description",
    "initial_state",
    "summary",
    "objectives",
    "hints",
    "what_you_will_learn",
)

HERO_SLUGS = frozenset({
    "cv-vm-backup-missing-client",
    "ontap-volume-offline",
    "powermax-masking-broken",
    "dc-failed-nic-reseat",
    "dc-disk-replacement",
    "soc-ransomware-quarantine",
    "soc-brute-force-block-ip",
    "win-sccm-patch-failed",
})

MIN_DESC_LEN = 280
MIN_HINTS = 3
MIN_OBJECTIVES = 2


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _flatten_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, dict):
                parts.append(str(item.get("content") or item.get("title") or ""))
            else:
                parts.append(str(item))
        return "\n".join(parts)
    if isinstance(value, dict):
        return "\n".join(str(v) for v in value.values())
    return str(value)


def lint_file(path: Path) -> list[str]:
    errors: list[str] = []
    try:
        data = _load(path)
    except Exception as exc:  # noqa: BLE001
        return [f"YAML parse error: {exc}"]

    slug = data.get("slug") or path.parent.name
    for key in REQUIRED_TOP:
        if not data.get(key):
            errors.append(f"missing required field `{key}`")

    desc = _flatten_text(data.get("description"))
    if len(desc.strip()) < MIN_DESC_LEN:
        errors.append(f"description too short ({len(desc.strip())} < {MIN_DESC_LEN})")

    for section in TICKET_SECTIONS:
        if section not in desc:
            errors.append(f"description missing ticket section `{section}`")

    objectives = data.get("objectives") or []
    if not isinstance(objectives, list) or len(objectives) < MIN_OBJECTIVES:
        errors.append(f"need at least {MIN_OBJECTIVES} objectives")

    hints = data.get("hints") or []
    if not isinstance(hints, list) or len(hints) < MIN_HINTS:
        errors.append(f"need at least {MIN_HINTS} progressive hints")
    else:
        costs = []
        for h in hints:
            if isinstance(h, dict):
                costs.append(h.get("cost", 0))
                content = (h.get("content") or "").strip()
                if len(content) < 40:
                    errors.append("hint content too thin (< 40 chars)")
        if costs and sorted(costs) != costs:
            errors.append("hint costs should be non-decreasing (progressive ladder)")

    # Learner-facing banned words (internal lab_mode: simulation is OK).
    for field in LEARNER_FIELDS:
        text = _flatten_text(data.get(field))
        # Strip known-safe anti-cheating phrasing before scanning.
        scan_text = _SAFE_PHRASES.sub("", text)
        for m in BANNED_LEARNER.finditer(scan_text):
            word = m.group(0)
            errors.append(f"learner-facing `{field}` contains banned word `{word}`")

    # Scenario-scoped infrastructure declaration (recommended → required for heroes).
    consoles = data.get("consoles") or data.get("lab_consoles")
    lab_servers = data.get("lab_servers")
    if slug in HERO_SLUGS:
        if not consoles:
            errors.append("hero scenario missing `consoles` (which GUIs/tools to open)")
        if not lab_servers:
            errors.append("hero scenario missing `lab_servers` (scenario-scoped hosts)")

    # Environment resolver consistency (wrong Hosted-as / missing IDE / companion).
    errors.extend(_env_resolver_errors(data, path))

    return errors


# Technology folder / field → expected primary surfaces
_CODING_TECHS = frozenset({
    "javascript", "react", "java", "html", "shell-script", "nodejs", "typescript", "python",
})
# Academy packs that must open Coding IDE (migrated). typescript remains soft until reseeding.
_CODING_IDE_ACADEMY_TECHS = frozenset({
    "javascript", "react", "java", "html", "shell-script", "nodejs", "python",
})
_CLOUD_SIM = {
    "aws": "aws",
    "azure": "azure",
    "gcp": "gcp",
    "openstack": "openstack",
    "vmware": "vmware",
    "datacenter": "datacenter",
    "ansible": "awx",
    "ansible-awx": "awx",
}


def _norm_list(val) -> list[str]:
    if not isinstance(val, list):
        return []
    return [str(x).strip().lower() for x in val if str(x).strip()]


def _env_resolver_errors(data: dict, path: Path) -> list[str]:
    """Catch mismatches that put learners in the wrong console (VMware-on-DC, etc.)."""
    errs: list[str] = []
    tech_dir = path.parent.parent.name.lower()
    sim = str(data.get("simulation_type") or "").strip().lower()
    hosted = str(data.get("hosted_as") or "").strip().lower()
    consoles = _norm_list(data.get("consoles") or data.get("lab_consoles"))
    vmware_link = data.get("vmware_link") is True
    coding_mode = bool(data.get("coding_mode"))
    tech_field = str(data.get("technology") or "").strip().lower()

    # Coding IDE academy packs (migrated techs) need coding_mode + coding_spec.files.
    slug = str(data.get("slug") or path.parent.name)
    is_academy = slug.startswith("academy-")
    ide_tech = tech_dir in _CODING_IDE_ACADEMY_TECHS or any(
        t in tech_field for t in _CODING_IDE_ACADEMY_TECHS
    )
    # A shell lab graded by running the learner's script on the lab host (graded_family shell_practice) is worked in
    # the terminal; it has no editor files, so the editor rule does not apply to it.
    terminal_graded = data.get("graded_family") == "shell_practice"
    if ide_tech and is_academy and not terminal_graded:
        if not coding_mode and "coding" not in consoles:
            errs.append(
                "coding technology academy lab missing `coding_mode: true`"
            )
        spec = data.get("coding_spec") if isinstance(data.get("coding_spec"), dict) else {}
        files = spec.get("files") if isinstance(spec, dict) else None
        if coding_mode and (not isinstance(files, list) or not files):
            errs.append("coding_mode academy lab missing `coding_spec.files`")

    # Soft gate for other coding techs (typescript) when consoles declared
    coding_tech = tech_dir in _CODING_TECHS or any(t in tech_field for t in _CODING_TECHS)
    if (
        coding_tech
        and not ide_tech
        and is_academy
        and consoles
        and not coding_mode
        and "coding" not in consoles
    ):
        errs.append(
            "coding technology academy lab with consoles missing `coding_mode: true`"
        )

    # A cross-technology lab declares every console it uses; the VMware link there is a second console beside a Linux
    # or datacenter host, not a claim that the lab is hosted on VMware.
    cross = data.get("cross_technology") or "cross-technology" in _norm_list(data.get("tags"))
    if vmware_link and not (cross and "vmware" in consoles):
        if not hosted:
            errs.append("`vmware_link: true` requires `hosted_as` in {vmware, esxi, vsphere}")
        elif hosted not in ("vmware", "esxi", "vsphere"):
            errs.append(
                f"`vmware_link: true` but hosted_as={hosted!r} (expected vmware)"
            )
        if hosted == "datacenter":
            errs.append("`vmware_link: true` must not use hosted_as=datacenter")

    # Labs run on the PeopleSoft console should declare hosted_as (persona / env resolver). PeopleSoft project labs
    # worked in a terminal (simulation_type rhel) resolve from the simulation type.
    if (tech_dir == "peoplesoft" or "peoplesoft" in tech_field) and sim == "peoplesoft":
        if not hosted:
            errs.append("peoplesoft scenario missing `hosted_as`")

    # simulation_type cloud/DC should agree with hosted_as when both set
    if sim in _CLOUD_SIM and hosted:
        expect = _CLOUD_SIM[sim]
        # baremetal GPU labs may host as baremetal while sim=gpu — allow
        if sim not in ("gpu", "generic", "rhel") and hosted not in (expect, sim, "baremetal", "linux"):
            # Soft: only flag clear cloud↔wrong-cloud conflicts
            cloud_hosts = {"aws", "azure", "gcp", "openstack", "vmware", "datacenter"}
            if hosted in cloud_hosts and expect in cloud_hosts and hosted != expect:
                errs.append(
                    f"simulation_type={sim!r} conflicts with hosted_as={hosted!r}"
                )

    # Controller labs should expose the AWX console; project-file labs (graded in the workbench) have no controller.
    if (tech_dir in ("ansible",) or "ansible" in tech_field) and sim in ("ansible", "ansible-awx", ""):
        if not data.get("awx_link") and "awx" not in consoles and "ansible" not in consoles:
            if slug.startswith("academy-") or consoles:
                errs.append("ansible lab missing `awx_link: true` or consoles including `awx`")
        if consoles and "awx" not in consoles and "ansible" not in consoles:
            errs.append("ansible lab declares consoles but omits `awx`")

    # AWS sim without aws console when consoles list present
    if sim == "aws" and consoles and "aws" not in consoles:
        errs.append("simulation_type=aws but consoles omit `aws`")

    return errs


def iter_scenario_files(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for base in paths:
        if base.is_file() and base.name == "scenario.yaml":
            files.append(base)
            continue
        if not base.exists():
            continue
        files.extend(sorted(base.rglob("scenario.yaml")))
    return files


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--paths",
        nargs="*",
        default=[],
        help="Roots to scan (default: hero packs + windows SCCM)",
    )
    ap.add_argument("--all", action="store_true", help="Scan entire scenarios/ tree")
    ap.add_argument("--strict-heroes", action="store_true", help="Fail if any hero fails")
    ap.add_argument("--max-failures", type=int, default=0, help="Allow N non-hero failures")
    args = ap.parse_args()

    if args.all:
        roots = [SCEN]
    elif args.paths:
        roots = [Path(p) if Path(p).is_absolute() else ROOT / p for p in args.paths]
    else:
        roots = [
            SCEN / "commvault",
            SCEN / "netapp",
            SCEN / "dellemc",
            SCEN / "datacenter",
            SCEN / "soc",
            SCEN / "windows" / "win-sccm-patch-failed",
        ]

    files = iter_scenario_files(roots)
    if not files:
        print("No scenario.yaml files found", file=sys.stderr)
        return 2

    hero_fail = 0
    other_fail = 0
    total_errs = 0
    for path in files:
        errs = lint_file(path)
        if not errs:
            continue
        rel = path.relative_to(ROOT)
        slug = path.parent.name
        print(f"\n{rel}")
        for e in errs:
            print(f"  - {e}")
        total_errs += len(errs)
        if slug in HERO_SLUGS:
            hero_fail += 1
        else:
            other_fail += 1

    print(
        f"\nScanned {len(files)} scenarios; "
        f"{hero_fail} hero files failed, {other_fail} other files failed, "
        f"{total_errs} findings."
    )

    # Heroes are always held to zero-tolerance regardless of --strict-heroes
    # (that flag only controls whether the CALLER additionally wants a hard
    # failure signal; heroes failing is always reported and always fails).
    if hero_fail:
        return 1
    if other_fail > args.max_failures:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
