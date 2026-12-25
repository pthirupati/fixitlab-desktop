#!/usr/bin/env python3
"""Pair the NetApp, Dell EMC, Commvault and data-centre combined-ticket labs by the topic in their slug.

Every lab grades two faults of its own topic: the state-graded families in apps/vmware_sim/<engine>_topic_faults.py plus
the hand-written faults listed in ON_TOPIC. Pairs are unique and the choice is deterministic, so a rerun regenerates the
same files. Only the entries of these four engines in practice_composites.json are changed, under a file lock.

  backend/.venv/bin/python scripts/retopic_composites.py [--dry-run]
Prove the result with tools/verify_labs.py.
"""
from __future__ import annotations

import argparse
import collections
import fcntl
import hashlib
import importlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import practice_infra_authoring as pa  # noqa: E402

ENGINES = ("netapp", "dellemc", "commvault", "datacenter")

ON_TOPIC = {
    "netapp": {
        "svm": ["na-svm-stopped-nfs"],
        "volumes": ["na-volume-offline-recovery", "na-autosize-enable", "na-volume-move-balance", "na-quota-qtree-exceeded",
                    "na-user-quota-home-dirs", "na-efficiency-reclaim-space", "na-thin-overcommit-guard", "na-aggr-full-resize-blocked"],
        "luns": ["na-lun-initiator-mapping"],
        "nfs": ["na-nfs-export-client-denied", "na-export-rule-order", "na-svm-stopped-nfs"],
        "smb": ["na-cifs-share-open-to-everyone"],
        "snapshots": ["na-snapshot-space-reclaim", "na-snapshot-policy-missing", "na-snapshot-autodelete", "na-arp-ransomware-restore"],
        "snapmirror": ["na-snapmirror-broken-resync", "na-snapmirror-rpo-lag", "na-snapmirror-uninitialized-peer",
                       "na-cluster-peer-dr-build", "na-dr-failover-promote"],
        "aggregates": ["na-aggr-full-keep-all-data", "na-aggr-full-resize-blocked", "na-disk-failed-no-spare", "na-thin-overcommit-guard"],
        "qos": ["na-qos-noisy-neighbor"],
        "host-mapping": ["na-lun-initiator-mapping", "na-nfs-export-client-denied"],
    },
    "dellemc": {
        "storage-pools": ["dellemc-srp-near-full", "dellemc-subscription-limit"],
        "volumes": ["dellemc-expand-srdf-volume", "dellemc-new-volume-not-in-sg", "dellemc-ps-volume-not-visible"],
        "snapshots": ["dellemc-snapshot-restore-corruption", "dellemc-snapshot-cleanup-linked", "dellemc-snapvx-dev-clone",
                      "dellemc-ps-protection-policy"],
        "replication": ["dellemc-srdf-link-down", "dellemc-srdf-suspended-resume", "dellemc-srdf-dr-failover-drill"],
        "host-mapping": ["powermax-masking-broken", "dellemc-initiator-wrong-host", "dellemc-new-volume-not-in-sg",
                         "dellemc-ps-volume-not-visible"],
        "iscsi": ["dellemc-ps-volume-not-visible"],
        "fc": ["dellemc-initiator-not-logged-in", "dellemc-single-path-redundancy", "dellemc-port-offline"],
        "thin-provisioning": ["dellemc-compression-capacity", "dellemc-subscription-limit"],
        "capacity": ["dellemc-dd-capacity-cleaning", "dellemc-srp-near-full"],
        "alerts": ["dellemc-idrac-fan-failure-thermal", "dellemc-port-offline", "dellemc-dd-quota-exceeded",
                   "dellemc-vx-upgrade-precheck-fails", "dellemc-dd-filesys-disabled"],
    },
    "commvault": {
        "vmware-discovery": [],
        "backup-plans": ["cv-plan-sla-missed"],
        "incremental-backup": [],
        "full-backup": [],
        "restore": ["cv-restore-browse-index", "cv-restore-corrupt-latest", "cv-restore-secondary-copy", "cv-restore-out-of-place",
                    "cv-restore-retention-expired"],
        "media-agents": ["cv-mediaagent-failover", "cv-mountpath-write-disabled"],
        "storage-policies": ["cv-backup-policy-disabled", "cv-selective-copy-retention", "cv-auxcopy-throttle",
                             "cv-aging-blocked-aux-copy"],
        "alerts": ["cv-alerts-smtp-failing"],
        "reporting": ["cv-plan-sla-missed"],
        "commserve": ["cv-commserve-dr-backup", "cv-rbac-restore-operator", "cv-activity-control-maintenance"],
    },
    "datacenter": {
        "racks": ["dc-fac-hotspot-containment-gaps"],
        "pdu": ["dc-fac-pdu-overload-trip", "dc-fac-single-corded-feed-loss", "dc-power-supply-replace"],
        "cooling": ["dc-fac-crac-chilled-water-loss", "dc-fac-hotspot-containment-gaps", "dc-fac-underfloor-leak-response",
                    "dc-fan-thermal-replace"],
        "cabling": ["dc-failed-nic-reseat", "dc-net-storage-path-down"],
        "servers": ["dc-bios-bmc-reflash", "dc-dimm-ecc-replace", "dc-disk-replacement", "dc-failed-nic-reseat",
                    "dc-fan-thermal-replace", "dc-power-supply-replace", "dc2-epsa-triage", "dc2-idrac-mgmt-audit",
                    "dc2-idrac-crash-cart-ip", "dc2-fw-bios-prereq-chain", "dc2-fw-nic-after-swap", "dc2-support-psu-case",
                    "dc2-support-drive-case", "dc2-support-fan-case", "dc2-support-dimm-case"],
        "switches": ["dc-net-tor-uplink-down", "dc-net-vlan-isolation", "dc-net-bgp-transit-down"],
        "ups": ["dc-fac-utility-loss-generator-ride"],
        "fiber": ["dc-net-fibre-trunk-cut"],
        "inventory": ["dc2-cmdb-swap-reconcile"],
        "hardware-replace": ["dc-dimm-ecc-replace", "dc-disk-replacement", "dc-fan-thermal-replace", "dc-power-supply-replace",
                             "dc2-support-psu-case", "dc2-support-drive-case", "dc2-support-fan-case", "dc2-support-dimm-case",
                             "dc2-fw-nic-after-swap"],
    },
}

# Pairs whose two faults touch the same objects, so one seed, fix or constraint undoes the other (found by
# tools/verify_labs.py). A name is a fault key or a family (topic/name).
BANNED: set[frozenset] = {frozenset(p) for p in (
    ("cooling/cdu", "cooling/setpoint"), ("fiber/crossconnect", "fiber/twocuts"), ("fiber/crossconnect", "fiber/carrier"),
    ("switches/mpls", "dc-net-bgp-transit-down"), ("switches/mpls", "dc-net-vlan-isolation"),
    ("switches/evpn", "dc-net-bgp-transit-down"), ("switches/evpn", "dc-net-vlan-isolation"),
    ("media-agents/services", "cv-mediaagent-failover"), ("media-agents/failover", "cv-mediaagent-failover"),
    ("media-agents/mountpath", "cv-mediaagent-failover"), ("reporting/slaplan", "cv-plan-sla-missed"),
    ("reporting/slabackup", "cv-plan-sla-missed"), ("thin-provisioning/overflow", "dellemc-compression-capacity"),
    ("thin-provisioning/reclaim", "dellemc-subscription-limit"), ("na-cluster-peer-dr-build", "na-dr-failover-promote"),
    ("tf-datacenter-pdu-breaker-3", "tf-datacenter-pdu-cord-2"),
    ("dc-bios-bmc-reflash", "dc2-idrac-mgmt-audit"),
    ("dc-bios-bmc-reflash", "dc2-support-dimm-case"),
    ("dc-bios-bmc-reflash", "dc2-support-fan-case"),
    ("dc-dimm-ecc-replace", "dc-disk-replacement"),
    ("dc-dimm-ecc-replace", "dc2-epsa-triage"),
    ("dc-dimm-ecc-replace", "dc2-support-fan-case"),
    ("dc-disk-replacement", "dc2-support-drive-case"),
    ("dc-disk-replacement", "dc2-support-psu-case"),
    ("dc-fan-thermal-replace", "dc2-fw-nic-after-swap"),
    ("dc-fan-thermal-replace", "dc2-idrac-mgmt-audit"),
    ("dc-fan-thermal-replace", "dc2-support-dimm-case"),
    ("dc-power-supply-replace", "dc2-fw-bios-prereq-chain"),
    ("dc-power-supply-replace", "dc2-support-drive-case"),
    ("dc-power-supply-replace", "dc2-support-fan-case"),
    ("dc-power-supply-replace", "dc2-support-psu-case"),
    ("dc2-epsa-triage", "dc2-support-psu-case"),
    ("dc2-fw-bios-prereq-chain", "dc2-idrac-mgmt-audit"),
    ("dc2-fw-nic-after-swap", "dc2-support-drive-case"),
    ("dc2-fw-nic-after-swap", "dc2-support-fan-case"),
    ("dc2-fw-nic-after-swap", "dc2-support-psu-case"),
    ("dc2-idrac-crash-cart-ip", "dc2-support-drive-case"),
    ("dc2-support-dimm-case", "dc2-support-fan-case"),
    ("dc2-support-dimm-case", "dc2-support-psu-case"),
    ("dc-bios-bmc-reflash", "dc2-fw-bios-prereq-chain"),
    ("dc-bios-bmc-reflash", "dc2-support-drive-case"),
    ("dc-dimm-ecc-replace", "dc2-fw-nic-after-swap"),
    ("dc-dimm-ecc-replace", "dc2-support-dimm-case"),
    ("dc-dimm-ecc-replace", "dc2-support-psu-case"),
    ("dc-disk-replacement", "dc2-fw-nic-after-swap"),
    ("dc-disk-replacement", "dc2-idrac-crash-cart-ip"),
    ("dc-disk-replacement", "dc2-support-fan-case"),
    ("dc-fac-underfloor-leak-response", "tf-datacenter-cooling-cdu-2"),
    ("dc-fan-thermal-replace", "dc2-epsa-triage"),
    ("dc-fan-thermal-replace", "dc2-support-psu-case"),
    ("dc-net-bgp-transit-down", "tf-datacenter-switches-vlan-2"),
    ("dc-net-vlan-isolation", "tf-datacenter-switches-shutdown-3"),
    ("dc-power-supply-replace", "dc2-fw-nic-after-swap"),
    ("dc-power-supply-replace", "dc2-idrac-mgmt-audit"),
    ("dc2-epsa-triage", "dc2-support-dimm-case"),
    ("dc2-fw-nic-after-swap", "dc2-support-dimm-case"),
    ("dc2-idrac-mgmt-audit", "dc2-support-dimm-case"),
    ("dc2-support-dimm-case", "dc2-support-drive-case"),
    ("dc2-support-drive-case", "dc2-support-fan-case"),
    ("dc2-support-drive-case", "dc2-support-psu-case"),
    ("dc2-support-fan-case", "dc2-support-psu-case"),
    ("dellemc-subscription-limit", "tf-dellemc-thin-provisioning-overflow-2"),
    ("na-dr-failover-promote", "na-snapmirror-uninitialized-peer"),
    ("tf-datacenter-inventory-quarantine-2", "tf-datacenter-inventory-restock-1"),
    ("tf-datacenter-inventory-quarantine-4", "tf-datacenter-inventory-restock-3"),
    ("dc-bios-bmc-reflash", "dc2-fw-bios-prereq-chain"),
    ("dc-bios-bmc-reflash", "dc2-support-drive-case"),
    ("dc-dimm-ecc-replace", "dc2-fw-nic-after-swap"),
    ("dc-dimm-ecc-replace", "dc2-support-dimm-case"),
    ("dc-dimm-ecc-replace", "dc2-support-psu-case"),
    ("dc-disk-replacement", "dc2-fw-nic-after-swap"),
    ("dc-disk-replacement", "dc2-idrac-crash-cart-ip"),
    ("dc-disk-replacement", "dc2-support-fan-case"),
    ("dc-fac-underfloor-leak-response", "tf-datacenter-cooling-cdu-2"),
    ("dc-fan-thermal-replace", "dc2-epsa-triage"),
    ("dc-fan-thermal-replace", "dc2-support-psu-case"),
    ("dc-net-bgp-transit-down", "tf-datacenter-switches-vlan-2"),
    ("dc-net-vlan-isolation", "tf-datacenter-switches-shutdown-3"),
    ("dc-power-supply-replace", "dc2-fw-nic-after-swap"),
    ("dc-power-supply-replace", "dc2-idrac-mgmt-audit"),
    ("dc2-epsa-triage", "dc2-support-dimm-case"),
    ("dc2-fw-nic-after-swap", "dc2-support-dimm-case"),
    ("dc2-idrac-mgmt-audit", "dc2-support-dimm-case"),
    ("dc2-support-dimm-case", "dc2-support-drive-case"),
    ("dc2-support-drive-case", "dc2-support-fan-case"),
    ("dc2-support-drive-case", "dc2-support-psu-case"),
    ("dc2-support-fan-case", "dc2-support-psu-case"),
    ("dellemc-subscription-limit", "tf-dellemc-thin-provisioning-overflow-2"),
    ("na-dr-failover-promote", "na-snapmirror-uninitialized-peer"),
    ("tf-datacenter-inventory-quarantine-2", "tf-datacenter-inventory-restock-1"),
    ("tf-datacenter-inventory-quarantine-4", "tf-datacenter-inventory-restock-3"),
    ("dc-disk-replacement", "dc2-support-dimm-case"),
    ("dc-fac-underfloor-leak-response", "tf-datacenter-cooling-cdu-4"),
    ("dc-net-tor-uplink-down", "tf-datacenter-switches-mpls-3"),
    ("dc2-fw-bios-prereq-chain", "tf-datacenter-hardware-replace-nic-1"),
    ("dc2-fw-nic-after-swap", "tf-datacenter-hardware-replace-psu-2"),
    ("dc2-idrac-crash-cart-ip", "tf-datacenter-hardware-replace-fan-2"),
    ("dc2-support-drive-case", "tf-datacenter-hardware-replace-drive-4"),
    ("dc2-support-drive-case", "tf-datacenter-hardware-replace-nic-1"),
    ("dc2-support-fan-case", "tf-datacenter-hardware-replace-drive-4"),
    ("dc2-support-fan-case", "tf-datacenter-hardware-replace-fan-2"),
    ("dc2-support-psu-case", "tf-datacenter-hardware-replace-fan-1"),
    ("dc2-support-psu-case", "tf-datacenter-hardware-replace-fan-2"),
    ("dellemc-subscription-limit", "tf-dellemc-thin-provisioning-compression-3"),
    ("tf-datacenter-inventory-quarantine-1", "tf-datacenter-inventory-restock-1"),
    ("tf-datacenter-inventory-quarantine-4", "tf-datacenter-inventory-restock-4"),
    ("dc-fan-thermal-replace", "dc2-fw-bios-prereq-chain"),
    ("dc2-epsa-triage", "tf-datacenter-hardware-replace-drive-1"),
    ("dc2-fw-nic-after-swap", "tf-datacenter-hardware-replace-drive-2"),
    ("dc2-idrac-crash-cart-ip", "tf-datacenter-hardware-replace-fan-1"),
    ("dc2-support-dimm-case", "tf-datacenter-hardware-replace-fan-2"),
    ("dc2-support-drive-case", "tf-datacenter-hardware-replace-drive-2"),
    ("dc2-support-fan-case", "tf-datacenter-hardware-replace-nic-3"),
    ("dc2-support-psu-case", "tf-datacenter-hardware-replace-memory-1"),
    ("dc2-support-psu-case", "tf-datacenter-hardware-replace-psu-2"),
    ("dellemc-subscription-limit", "tf-dellemc-thin-provisioning-compression-2"),
    ("tf-datacenter-inventory-quarantine-4", "tf-datacenter-inventory-restock-1"),
    ("dc-power-supply-replace", "dc2-epsa-triage"),
    ("dc2-fw-bios-prereq-chain", "tf-datacenter-hardware-replace-fan-2"),
    ("dc2-fw-nic-after-swap", "tf-datacenter-hardware-replace-fan-2"),
    ("dc2-idrac-mgmt-audit", "tf-datacenter-hardware-replace-drive-2"),
    ("dc2-support-dimm-case", "tf-datacenter-hardware-replace-psu-2"),
    ("dc2-support-drive-case", "tf-datacenter-hardware-replace-fan-4"),
    ("dc2-support-drive-case", "tf-datacenter-hardware-replace-memory-1"),
    ("dc2-support-fan-case", "tf-datacenter-hardware-replace-drive-3"),
    ("dc2-support-psu-case", "tf-datacenter-hardware-replace-drive-2"),
    ("dellemc-subscription-limit", "tf-dellemc-thin-provisioning-overflow-3"),
    ("dc-fan-thermal-replace", "dc2-support-drive-case"),
    ("dc-power-supply-replace", "dc2-idrac-crash-cart-ip"),
    ("dc2-epsa-triage", "dc2-fw-nic-after-swap"),
    ("dc2-idrac-mgmt-audit", "tf-datacenter-hardware-replace-fan-2"),
    ("dc2-support-dimm-case", "tf-datacenter-hardware-replace-drive-2"),
    ("dc2-support-drive-case", "tf-datacenter-hardware-replace-nic-2"),
    ("dc2-support-fan-case", "tf-datacenter-hardware-replace-fan-4"),
    ("dc2-support-psu-case", "tf-datacenter-hardware-replace-nic-2"),
    ("dellemc-subscription-limit", "tf-dellemc-thin-provisioning-compression-4"),
    ("dc2-epsa-triage", "tf-datacenter-hardware-replace-fan-2"),
    ("dc2-fw-bios-prereq-chain", "tf-datacenter-hardware-replace-drive-2"),
    ("dc2-support-drive-case", "tf-datacenter-hardware-replace-memory-3"),
    ("dc2-support-drive-case", "tf-datacenter-hardware-replace-psu-2"),
    ("dc2-support-fan-case", "tf-datacenter-hardware-replace-psu-3"),
    ("dc2-support-psu-case", "tf-datacenter-hardware-replace-fan-3"),
    ("dc-power-supply-replace", "dc2-support-dimm-case"),
    ("dc2-support-drive-case", "tf-datacenter-hardware-replace-fan-2"),
    ("dc2-support-drive-case", "tf-datacenter-hardware-replace-nic-4"),
    ("dc2-support-fan-case", "tf-datacenter-hardware-replace-memory-3"),
    ("dc2-support-psu-case", "tf-datacenter-hardware-replace-psu-4"),
    ("dc2-support-drive-case", "tf-datacenter-hardware-replace-nic-3"),
    ("dc2-support-fan-case", "tf-datacenter-hardware-replace-fan-3"),
    ("dc2-support-psu-case", "tf-datacenter-hardware-replace-psu-3"),
    ("dc2-support-drive-case", "tf-datacenter-hardware-replace-psu-4"),
    ("dc2-support-fan-case", "tf-datacenter-hardware-replace-memory-2"),
    ("dc2-support-psu-case", "tf-datacenter-hardware-replace-memory-3"),
    ("dc2-support-drive-case", "tf-datacenter-hardware-replace-psu-3"),
    ("dc2-support-fan-case", "tf-datacenter-hardware-replace-nic-4"),
    ("dc2-support-psu-case", "tf-datacenter-hardware-replace-drive-3"),
    ("dc2-support-drive-case", "tf-datacenter-hardware-replace-memory-2"),
    ("dc2-support-fan-case", "tf-datacenter-hardware-replace-psu-4"),
    ("dc2-support-psu-case", "tf-datacenter-hardware-replace-nic-3"),
)}

# keys of a lab file that say what its faults are; everything else is the console the lab runs in
CONTENT = ("title", "description", "summary", "initial_state", "objectives", "hints", "what_you_will_learn", "prerequisites",
           "solution", "solution_explanation", "tasks", "limitations", "difficulty", "time_limit", "estimated_minutes", "tags",
           "lab_servers", "appears_in", "graded_family")


def slug_topic(slug: str) -> str:
    return re.sub(r"^academy-[a-z-]+?-\d{3}-[a-z]+-|-\d+$", "", slug)


def family_of(part: str, faults: dict) -> str:
    return faults[part].family if part in faults else part


def banned(a: str, b: str, faults: dict) -> bool:
    names = [{k, family_of(k, faults)} for k in (a, b)]
    return any(frozenset((x, y)) in BANNED for x in names[0] for y in names[1])


# a failed server component is a "servers" ticket as much as a "hardware-replace" one
ALSO = {("datacenter", "servers"): ("hardware-replace",)}

# labs graded on the support workflow refuse a direct part swap, so they never share a lab with one
BANNED |= {frozenset((f"dc2-support-{case}-case", f"hardware-replace/{name}"))
           for case in ("psu", "drive", "fan", "dimm") for name in ("psu", "fan", "drive", "memory", "nic")}
BANNED |= {frozenset((f"dc2-support-{case}-case", other)) for case in ("psu", "drive", "fan", "dimm")
           for other in ("dc-dimm-ecc-replace", "dc-disk-replacement", "dc-fan-thermal-replace", "dc-power-supply-replace")}


def topics_of(engine: str, topic: str) -> tuple:
    return (topic, *ALSO.get((engine, topic), ()))


def pool(engine: str, topic: str, faults: dict) -> list[str]:
    """New families taken round-robin, alternated with the hand-written faults of the topic."""
    families = collections.defaultdict(list)
    for key, f in faults.items():
        if f.topic in topics_of(engine, topic):
            families[f.family].append(key)
    rounds = max((len(v) for v in families.values()), default=0)
    new = [families[name][i] for i in range(rounds) for name in families if i < len(families[name])]
    old = list(ON_TOPIC[engine][topic])
    out = []
    while new or old:
        out += new[:1] + old[:1]
        new, old = new[1:], old[1:]
    return out


def choose_pairs(slugs: list[str], faults_by_engine: dict, engine_of: dict) -> dict:
    used: set = set()
    usage: collections.Counter = collections.Counter()
    position: collections.Counter = collections.Counter()
    out = {}
    for slug in sorted(slugs):
        engine, topic = engine_of[slug], slug_topic(slug)
        faults = faults_by_engine[engine]
        parts = pool(engine, topic, faults)
        at = position[(engine, topic)]
        position[(engine, topic)] += 1
        pair = None
        for shift in range(len(parts)):
            a = parts[(at + shift) % len(parts)]
            partners = [b for b in parts if family_of(b, faults) != family_of(a, faults) and frozenset((a, b)) not in used
                        and not banned(a, b, faults)]
            if partners:
                b = min(partners, key=lambda p: (usage[p], hashlib.sha1(f"{slug}{p}".encode()).hexdigest()))
                # hand-written seeds first: some replace whole collections (snapshots), families only add to them
                pair = sorted((a, b), key=lambda p: p in faults)
                break
        if pair is None:
            raise SystemExit(f"no unused on-topic pair left for {slug}")
        used.add(frozenset(pair))
        usage.update(pair)
        out[slug] = pair
    return out


def on_topic(engine: str, slug: str, parts: list[str], faults: dict) -> int:
    topic = slug_topic(slug)
    return sum(p in ON_TOPIC[engine][topic] or (p in faults and faults[p].topic in topics_of(engine, topic)) for p in parts)


def report(label: str, table: dict, faults_by_engine: dict) -> None:
    for engine in ENGINES:
        rows = [(s, e["parts"]) for s, e in table.items() if e["engine"] == engine]
        hits = [on_topic(engine, s, p, faults_by_engine[engine]) for s, p in rows]
        families = {family_of(p, faults_by_engine[engine]) for _s, ps in rows for p in ps}
        print(f"{label:6} {engine:10} labs {len(rows)}  on-topic {sum(h > 0 for h in hits)}  both {sum(h == 2 for h in hits)}  "
              f"distinct faults {len({p for _s, ps in rows for p in ps})}  families {len(families)}")


def lab_file(slug: str) -> Path:
    found = list((ROOT / "scenarios").glob(f"*/{slug}/scenario.yaml"))
    if len(found) != 1:
        raise SystemExit(f"{slug}: {len(found)} scenario files")
    return found[0]


def read_lab(slug: str) -> dict:
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    path = lab_file(slug)
    data = yaml.load(path.read_text(encoding="utf-8"), Loader=loader)
    data["_path"], data["_tech"] = path, path.parts[-3]
    return data


def write_lab(lab: dict, pair: list[str], faults: dict, kit, cache: dict) -> tuple[str, str, bool]:
    console = {k: v for k, v in lab.items() if k not in CONTENT and not k.startswith("_")}
    parts = []
    for n, key in enumerate(pair):
        if key in faults:
            part = kit.scenario(faults[key])
            if n == 0:          # the writer takes the console fields from the first part
                part = {**console, **part}
        else:
            if key not in cache:
                cache[key] = read_lab(key)
            part = cache[key]
        parts.append(part)
    identity = {k: lab[k] for k in ("slug", "technology", "category", "is_free", "xp_reward", "linked_tutorial", "jira_priority")
                if k in lab}
    identity["tags"] = list(dict.fromkeys(t for p in parts for t in p.get("tags") or []))
    data = pa.build(identity, parts, None)
    if not data.get("lab_servers") and lab.get("lab_servers"):
        data["lab_servers"] = lab["lab_servers"][:1]
    text = yaml.dump(data, Dumper=pa.Dumper, sort_keys=False, allow_unicode=True, width=110)
    changed = lab["_path"].read_text(encoding="utf-8") != text
    if changed:
        tmp = lab["_path"].with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, lab["_path"])
    return data["title"], data["summary"], changed


def update_table(entries: dict) -> None:
    """Replace only ``entries`` in the shared table: lock, re-read, write atomically."""
    while True:
        handle = open(pa.TABLE, "r", encoding="utf-8")
        fcntl.flock(handle, fcntl.LOCK_EX)
        if os.fstat(handle.fileno()).st_ino == os.stat(pa.TABLE).st_ino:
            break
        handle.close()          # another writer replaced the file while we waited
    with handle:
        table = json.load(handle)
        table.update(entries)
        fd, tmp = tempfile.mkstemp(dir=pa.TABLE.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(json.dumps(table, indent=1, sort_keys=True) + "\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, pa.TABLE)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    pa.setup_django()
    kit = importlib.import_module("apps.vmware_sim.infra_fault_kit")
    faults = {engine: kit.load(engine) for engine in ENGINES}
    table = json.loads(pa.TABLE.read_text(encoding="utf-8"))
    mine = {s: e for s, e in table.items() if e["engine"] in ENGINES}
    report("before", mine, faults)
    pairs = choose_pairs(list(mine), faults, {s: e["engine"] for s, e in mine.items()})
    new = {s: {**mine[s], "parts": p} for s, p in pairs.items()}
    report("after", new, faults)
    if args.dry_run:
        return 0
    cache: dict = {}
    changed = 0
    for slug, pair in pairs.items():
        engine = mine[slug]["engine"]
        new[slug]["title"], new[slug]["ticket"], wrote = write_lab(read_lab(slug), pair, faults[engine], kit, cache)
        changed += wrote
    update_table(new)
    print("lab files changed:", changed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
