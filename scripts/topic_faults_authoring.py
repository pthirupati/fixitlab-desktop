#!/usr/bin/env python3
"""Give every ``bm_modules`` and ``gpu`` combined-ticket lab faults of the topic named in its slug (audit CT-30, LB-13).

Named labs get the fault written for that slug; academy labs get a unique pair from their topic's pool. Updates only those
entries of ``practice_composites.json`` (under a file lock, atomically) and rewrites their scenario files.

  backend/.venv/bin/python scripts/topic_faults_authoring.py
"""
from __future__ import annotations

import collections
import fcntl
import hashlib
import itertools
import json
import os
import re
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import practice_infra_authoring as A  # noqa: E402

MINE = ("bm_modules", "gpu")
ACADEMY = re.compile(r"^academy-(ai-infra|gpu|baremetal)-\d+-[a-z]+-(.+?)(?:-\d+)?$")
POOL_TAG = {"nic-teaming": "nicteam"}
BM_POOLS = {"ipmi": ("pass", "address", "manual", "ipmi15", "redfish", "privilege", "userdisabled", "bmclink"),
            "maas": ("locked", "recommission", "kernel", "staticip", "efi", "erase")}
# named labs that are served by an existing graded fault
NAMED = {
    "ai-infra-dcops-bmc-unreachable": ["bm:bmclink", "bm:address"],
    "ai-infra-dcops-h100-thermal-rma": ["bm:fan"],
    "ai-infra-dcops-pxe-vlan-boot-fail": ["bm:nic", "bm:bootorder"],
    "ai-infra-dcops-thermal-commission-stuck": ["bm:airflow"],
    "ai-infra-dcops-maas-commission-gpu-node": ["bm:manual"],
    "ai-infra-esc-dcgm-exporter-blank": ["gn-dcgm-exporter-scrape"],
    "baremetal-ipmi-lan-disabled": ["bm:redfish"],
    "baremetal-rhel-ipmi-lab": ["bm:manual", "bm:privilege"],
    "sim-baremetal-ipmi": ["bm:address", "bm:pass"],
    "configure-ipmi-user": ["bm:userdisabled"],
    "sim-bm-disk-smart": ["bm:disk"],
    "sim-bm-nic-down": ["bm:nic"],
    "sim-bm-pxe-fail": ["bm:bootorder"],
    "sim-bm-thermal": ["bm:airflow", "bm:fan"],
    "sim-bm-raid-degraded": ["t:raid-md-failed-member"],
    "baremetal-sel-full": ["t:chassis-sel-full"],
    "gpu-clock-throttled-power": ["gn-power-cap-persistent"],
    "gpu-fabric-manager-down": ["gn-nvlink-fabric-link"],
    "gpu-xid-79-fell-off-bus": ["gn-xid79-drain-cycle"],
    "gpu-k8s-device-plugin-daemonset": ["gn-k8s-gpu-not-advertised"],
    "gpu-nvlink-degraded": ["gn-nvlink-fabric-link"],
    "gpu-thermal-throttle-airflow": ["gn-thermal-gpu5-airflow"],
    "sim-gpu-container-toolkit": ["gn-docker-nvidia-runtime"],
    "sim-gpu-driver-mismatch": ["gn-driver-cuda-too-old"],
    "sim-gpu-fallen-off": ["gn-xid79-drain-cycle"],
    "sim-gpu-mig": ["t:gpu-mig-not-enabled", "t:gpu-mig-profile-wrong"],
    "sim-gpu-oom": ["gn-vram-oom-holder"],
}


def conflicts(a, b) -> bool:
    """Two faults that would read or write the same thing cannot share a lab."""
    def marks(f):
        out = set()
        for k in f.knobs:
            if k.path or k.apply == "bios":
                out.add((k.path, k.key))
            for spec in k.show:
                if not spec[0].startswith(("racadm getversion", "racadm get BIOS", "racadm get iDRAC")):
                    out.add(spec[0])
                else:
                    out.add((spec[0], spec[1]))
            for step in k.sets:
                if step[0] not in ("reboot", "racadm serveraction powercycle"):
                    out.add(step[0])
        return out
    return bool(marks(a) & marks(b))


def pick(slug, pool, used, usage, ok=lambda a, b: True):
    pairs = [p for p in itertools.combinations(sorted(pool), 2) if frozenset(p) not in used and ok(*p)]
    if not pairs:
        raise SystemExit(f"{slug}: no unused pair left in a pool of {len(pool)}")
    best = min(pairs, key=lambda p: (usage[p[0]] ** 2 + usage[p[1]] ** 2, hashlib.sha1(f"{slug}{p}".encode()).hexdigest()))
    used.add(frozenset(best))
    usage.update(best)
    return list(best)


def plan(labs: dict, faults: dict) -> dict:
    """slug -> (engine, parts) for every lab this script owns."""
    out, used, usage = {}, set(), collections.Counter()
    academy = []
    for slug in sorted(labs):
        m = ACADEMY.match(slug)
        if m:
            academy.append((m.group(2), slug))
            continue
        chosen = NAMED.get(slug) or ([f"t:{slug}"] if slug in faults else None)
        if chosen is None:
            raise SystemExit(f"no fault written for {slug}")
        if chosen[0].startswith("bm:"):
            out[slug] = ("bm_modules", [c[3:] for c in chosen])
        else:
            out[slug] = ("gpu", chosen)
        if len(chosen) == 2:
            used.add(frozenset(out[slug][1]))
        usage.update(out[slug][1])
    for topic, slug in academy:
        if topic in BM_POOLS:
            out[slug] = ("bm_modules", pick(slug, BM_POOLS[topic], used, usage))
            continue
        tag = POOL_TAG.get(topic, topic)
        pool = [f"t:{k}" for k, f in faults.items() if tag in f.topic.split()]
        out[slug] = ("gpu", pick(slug, pool, used, usage, lambda a, b: not conflicts(faults[a[2:]], faults[b[2:]])))
    return out


def approach(f, paths: list) -> str:
    """What to change for this particular fault, without giving the values away."""
    steps = []
    for k in f.knobs:
        if k.path:
            steps.append(f"the `{k.key.strip()}` entry in {k.path}")
        elif k.apply == "bios":
            steps.append(f"`racadm set {k.key} <value>` with a BIOS job and a power cycle")
        else:
            steps += [f"`{' '.join(c.split()[:3])} ...`" for c, *_ in k.sets[:3]]
    return f"For '{f.symptom.split('.')[0]}': work on " + "; ".join(dict.fromkeys(steps)) + f". Confirm with `{f.verify}`."


def topic_part(key: str, faults: dict, solution) -> dict:
    """A topic fault in the shape of a single-fault scenario, so the same writer can combine it."""
    f = faults[key]
    lines = solution(key)
    paths = list(dict.fromkeys(k.path for k in f.knobs if k.path))
    tasks = [("fix", f.goal, f"Start with: {f.look}")]
    if paths:
        tasks.append(("persist", f"Survives a restart: {f.title}", "Put the correct value in the configuration file."))
    tasks.append(("verify", f"Confirmed with `{f.verify}`: {f.title}", f"Run {f.verify} after the change."))
    where = f"Start with `{f.look}` and check it against the symptom: {f.symptom.split('.')[0]}."
    how = approach(f, paths)
    return {
        "title": f.title, "summary": f.symptom, "initial_state": f.symptom,
        "description": (f"SYMPTOM: {f.symptom} OBJECTIVE: {'; '.join(t[1] for t in tasks)}. RULES: Change only what the fault "
                        "needs and keep the rest of each configuration file. ENVIRONMENT: A physical server (gpu-node-07, Ubuntu 22.04) "
                        "that you reach through the lab terminal (typed commands) and a Files tab. LIMITATIONS: A training model of a "
                        "Linux server: only the commands and options the lab needs are implemented, and no hardware is touched."),
        "objectives": [t[1] for t in tasks], "difficulty": "medium", "time_limit": 900, "estimated_minutes": 10,
        "hints": [{"content": where}, {"content": f"Read the state first: {f.look}."}, {"content": how}, {"content": "Commands: " + " ; ".join(lines)}],
        "what_you_will_learn": [f.learn], "prerequisites": ["Basic Linux command line"],
        "solution": {"summary": " ; ".join(lines), "files_changed": paths, "commands_run": lines, "reference_docs": ""},
        "solution_explanation": f"{how} Commands, in order: " + " ; ".join(lines),
        "tasks": [{"id": i, "title": t, "description": h, "background": f.learn,
                   "validation": {"type": "custom_script", "script": "check.sh", "error_message": h}} for i, t, h in tasks],
    }


def update_table(changes: dict) -> None:
    """Change only our keys: lock the table itself, re-read, write atomically. Other authoring jobs write the same file."""
    while True:
        handle = open(A.TABLE, encoding="utf-8")
        fcntl.flock(handle, fcntl.LOCK_EX)
        if os.fstat(handle.fileno()).st_ino == os.stat(A.TABLE).st_ino:
            break
        handle.close()          # another writer replaced the file while we waited
    with handle:
        table = json.load(handle)
        table.update(changes)
        fd, tmp = tempfile.mkstemp(dir=A.TABLE.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(json.dumps(table, indent=1, sort_keys=True) + "\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, A.TABLE)


def main() -> int:
    A.setup_django()
    from apps.vmware_sim import gpu_topics
    from apps.vmware_sim.gpu_labs import LABS
    gpu_topics.load()
    sc = A.load()
    table = json.loads(A.TABLE.read_text())
    labs = {s: sc[s] for s, e in table.items() if e["engine"] in MINE}
    chosen = plan(labs, gpu_topics.FAULTS)
    base_bm = sc["bm-rack-services-down"]
    base_gpu = sc["gn-nccl-env-multigpu"]
    templates = {name: ({**{k: d[k] for k in A.BM_RUNTIME if k in d}}, d["_path"].parent / "check.sh", d["slug"])
                 for name, d in (("bm_modules", base_bm), ("gpu", base_gpu))}
    changes = {}
    for slug, (engine, parts) in sorted(chosen.items()):
        lab = sc[slug]
        runtime, stub, base_slug = templates[engine]
        if engine == "bm_modules":
            built = [A.bm_part(k, base_bm) for k in parts]
        else:
            built = [topic_part(p[2:], gpu_topics.FAULTS, gpu_topics.solution) if p.startswith("t:") else sc[p] for p in parts]
        topic = ACADEMY.match(slug)
        first = {**runtime, **built[0]}
        for key in A.BM_RUNTIME:
            if key in runtime:
                first[key] = runtime[key]
            else:
                first.pop(key, None)
        data = A.build(lab, [first, *built[1:]], None)
        data["slug"], data["technology"] = slug, lab["_tech"]
        data["difficulty"] = lab.get("difficulty") or data["difficulty"]
        data["tags"] = list(dict.fromkeys(["fix", "hands-on", lab["_tech"], topic.group(2) if topic else slug.split("-", 1)[1]]))
        if any(p.startswith("t:") and gpu_topics.FAULTS[p[2:]].topic == "rocm" for p in parts):
            data["environment"] = {**data["environment"], "nodes": [{**data["environment"]["nodes"][0], "os": "Ubuntu 22.04 MI300X node (modelled)"}],
                                   "pre_installed": ["amd-smi", "rocm-smi", "rocminfo", "docker", "systemctl"]}
        if len(built) == 1:
            for key in ("description", "summary", "initial_state"):
                data[key] = (data[key].replace("holds 1 tickets for you", "holds one ticket for you")
                             .replace("1 tickets at once: A: ", "").replace("All tickets are open on the same system at the same time, and every one must be closed in this one session.", "")
                             .replace("TICKET A (", "TICKET (").replace("Fixing one ticket must not undo another; the check verifies them all together.", "The check reads the live state."))
                if key == "initial_state":
                    data[key] = data[key].removeprefix("A: ")
            for hint in data["hints"]:
                hint["content"] = (hint["content"].replace("1 separate tickets are open; read every symptom", "Read the whole symptom")
                                   .replace("Ticket A: ", ""))
            data["solution"]["summary"] = data["solution"]["summary"].removeprefix("A: ")
            data["solution_explanation"] = re.sub(r"^Ticket A \([^)]*\): ", "", data["solution_explanation"])
        text = yaml.dump(data, Dumper=A.Dumper, sort_keys=False, allow_unicode=True, width=110)
        lab["_path"].write_text(text, encoding="utf-8")
        check = lab["_path"].parent / "check.sh"
        check.write_text(stub.read_text(encoding="utf-8").replace(base_slug, slug), encoding="utf-8")
        check.chmod(0o755)
        changes[slug] = {"engine": engine, "parts": parts, "title": data["title"], "ticket": data["summary"]}
    LABS  # noqa: B018  (imported so a bad part name fails here rather than in the app)
    update_table(changes)
    count = collections.Counter(e for e, _ in chosen.values())
    fams = {p for _, ps in chosen.values() for p in ps}
    combos = {tuple(sorted(ps)) for _, ps in chosen.values()}
    print(f"labs {len(chosen)} {dict(count)}; distinct faults used {len(fams)}; distinct fault sets {len(combos)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
