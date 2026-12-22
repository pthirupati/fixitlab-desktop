#!/usr/bin/env python3
"""Audit how the GPU/NVIDIA and AI-infrastructure labs are really graded.

Reproduces the numbers quoted in docs/implementation-progress.md (GPU / AI-infra section).

How these labs run (read from the code, then confirmed by this probe):

* `simulation_type: gpu` (every `scenarios/gpu` lab and 49 of the 195 `scenarios/ai-infra` labs) runs in the generic simulated
  RHEL shell (`UnifiedSimulationEngine` + `simulation_modules._register_gpu`).  `SimulationProvisioner.run_validation` has no GPU
  branch: it feeds the scenario's `check.sh` through `validation.validate_simulation_state`, which (a) fails closed on a planted
  "# broken configuration for <slug>" sentinel file until the file contains `FIXED-OK`, (b) grades registered slugs in
  `scripts/e2e_simulation_fix.py:_RS_MARKER_FIX` ONLY by "this file contains FIXED-OK", and (c) otherwise runs the lines of check.sh
  (for GPU clones that is just `nvidia-smi`, which is healthy by default).
* The other ai-infra labs run on `baremetal` / `datacenter` / `ansible-awx` / `terraform` engines and are graded by those engines.

For every scenario this script runs the REAL validation entry points on a fresh, untouched session and then plays the cheapest
learner shortcut.  Verdict, first match wins:

  untouched     the grader PASSES with no work (fail-open)
  marker        the grader passes after ``echo FIXED-OK >> <file>`` typed in the lab shell (no diagnosis, no fix)
  mismatch      the grader ignores the lab's title: what it inspects shares no GPU/AI-infra topic with the slug/title
                (every clone whose check is only `nvidia-smi`, or one engine template shared by many titles)
  dead          the grader cannot pass at all (no check line the simulator understands, NO_VALIDATION_SCRIPT)
  sound         none of the above (engine-state grader whose fault belongs to the title)

Retirement rule (used by scripts/gpu_lab_retire.py): retire every ACTIVE scenario whose verdict is not `sound`, plus exact
duplicates (same title AND same grader fingerprint) after the first copy.  Content is kept; `is_active: false` + `retired_reason`.

Usage:
  backend/.venv/bin/python scripts/gpu_lab_audit.py              # summary
  backend/.venv/bin/python scripts/gpu_lab_audit.py --list       # one line per scenario
  backend/.venv/bin/python scripts/gpu_lab_audit.py --json out.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

TECHS = ("gpu", "ai-infra")
NEW_PREFIXES = ("gn-", "inf-")  # the rebuilt, engine-graded labs (never audited as clones)

# --- topic vocabulary ---------------------------------------------------------------------------------------------------
TOPICS: dict[str, tuple[str, ...]] = {
    "driver": ("driver", "drivers", "nvidia-driver", "kernel-module", "modprobe", "nouveau", "dkms", "secureboot", "vbios", "wddm"),
    "smi": ("nvidia-smi", "smi", "query", "dmon", "pmon"),
    "cuda": ("cuda", "nvcc", "toolkit", "cuda-arch", "cuda-toolkit"),
    "ecc": ("ecc", "retired", "pages", "row-remap", "remap", "hbm", "hbm3", "hbm3e", "dbe"),
    "xid": ("xid", "xid-48", "xid-79", "fell-off", "fallen-off", "bus"),
    "thermal": ("thermal", "throttle", "throttled", "temperature", "airflow", "fan", "overheat"),
    "power": ("power", "power-cap", "cap", "clock", "clocks", "clock-locked"),
    "mig": ("mig", "mig-profile", "instance", "partition"),
    "nvlink": ("nvlink", "nvswitch", "fabric", "fabricmanager", "fabric-manager", "xgmi", "topology", "p2p", "pcie", "lane"),
    "k8s": ("k8s", "kubernetes", "device-plugin", "operator", "daemonset", "gpu-operator"),
    "container": ("container", "container-toolkit", "runtime", "cgroup", "cgroups", "docker", "containerd", "toolkit"),
    "dcgm": ("dcgm", "dcgmi", "dcgm-exporter", "exporter", "telemetry", "metrics", "monitoring", "diag"),
    "persistence": ("persistence", "persistenced"),
    "nccl": ("nccl", "rccl", "allreduce", "multi-gpu", "infiniband", "ib"),
    "oom": ("oom", "memory", "vram", "shared-memory", "shm"),
    "mps": ("mps",),
    "rocm": ("rocm", "amd", "kfd", "rccl"),
    "serving": ("vllm", "triton", "inference", "serve", "serving", "tensor-parallel", "kv-cache", "quantization", "autoscal"),
    "maas": ("maas", "commission", "commissioning", "rescue", "pxe", "dhcp", "ntp"),
    "lxd": ("lxd", "lxc", "passthrough", "container"),
    "image": ("packer", "image", "imagedev", "cloud-init", "libguestfs", "gpu-sanity"),
    "awx": ("awx", "ansible", "tower", "playbook", "rollout"),
    "dcops": ("dcops", "rma", "badge", "bmc", "racadm", "thermal", "tray", "sxm", "psb", "fieldiag", "chassis", "psu"),
    "vyos": ("vyos", "bgp", "vrrp", "firewall"),
    "numa": ("numa", "affinity", "hyperthreading", "pinning", "scheduler", "batch"),
    "terraform": ("terraform", "inventory", "iac"),
    "version": ("mismatch", "version", "compat", "compatibility", "pin"),
}
# What a failing grader message is ABOUT (the fault the lab really tests), as topics.
MESSAGE_SUBJECTS = (
    (r"load the nvidia driver|nvidia driver|kernel module", "driver"),
    (r"commission|rescue mode|rescue|pxe|dhcp|ntp server|machine \d", "maas"),
    (r"container .*(still|stopped)|batch-job|lxd", "lxd"),
    (r"packer image|packer", "image"),
    (r"job template|awx", "awx"),
    (r"power supply|chassis|psu|srv-r\d+", "dcops"),
    (r"thermal|gpu in srv", "thermal"),
    (r"terraform plan|terraform apply|terraform", "terraform"),
)
WORD_TO_TOPICS: dict[str, set[str]] = defaultdict(set)
for _t, _ws in TOPICS.items():
    for _w in _ws:
        WORD_TO_TOPICS[_w].add(_t)
GENERIC_SUBJECTS = {"smi"}  # a bare nvidia-smi says nothing about which fault the lab is about
STRIP_PREFIX = re.compile(r"^academy-[a-z\-]*?-\d{3}-(learn|build|operate|troubleshoot|production|security|automation|"
                          r"observability|scale|migrate|optimize|integration)-")


def _tokens(text: str) -> set[str]:
    parts = [w for w in re.split(r"[^a-z0-9]+", (text or "").lower()) if w]
    joined = {a + "-" + b for a, b in zip(parts, parts[1:])}
    return set(parts) | joined | {t.replace("-", "") for t in joined}


def topics_of(slug: str, title: str) -> set[str]:
    """Topics the lab's SLUG names (titles of cloned labs mention incidental words, so they are not used)."""
    s = STRIP_PREFIX.sub("", slug)
    toks = _tokens(s.replace("-", " "))
    out: set[str] = set()
    for t in toks:
        out |= WORD_TO_TOPICS.get(t, set())
    return out


def subjects_of_message(msg: str) -> set[str]:
    return {t for rx, t in MESSAGE_SUBJECTS if re.search(rx, (msg or "").lower())}


def subjects_of_script(check_sh: str, marker_path: str) -> set[str]:
    out: set[str] = set()
    text = marker_path
    for t in _tokens(re.sub(r"[/_.]", " ", text)):
        out |= WORD_TO_TOPICS.get(t, set())
    if re.search(r"nvidia-smi", check_sh):
        out.add("smi")
    if re.search(r"dcgmi", check_sh):
        out.add("dcgm")
    return out


# --- real probes ----------------------------------------------------------------------------------------------------------
def _gpu_probe(args: tuple) -> dict:
    slug, check_sh = args
    out = {"untouched": None, "untouched_msg": "", "marker_path": "", "marker_gameable": None, "dead": False,
           "sim_error": "", "grader_kind": ""}
    try:
        import django
        django.setup()
        from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine
        from apps.labs.provisioner.simulation.validation import (
            _marker_paths_by_slug, resolve_simulation_validation_script, validate_simulation_state)
        eng = UnifiedSimulationEngine(slug, "gpu")
        eng.lab_session_id = "audit-" + slug
        script = resolve_simulation_validation_script(slug, check_sh)
        state = eng.shell.state
        out["script_sha"] = hashlib.sha1(script.encode()).hexdigest()[:10]
        ok, msg = validate_simulation_state(state, script, engine=eng)
        out["untouched"], out["untouched_msg"] = bool(ok), str(msg)[:160]
        if not ok and ("No validation checks matched" in msg or "not configured" in msg or msg == "NO_VALIDATION_SCRIPT"):
            out["dead"] = True
        mp = _marker_paths_by_slug().get(slug, "")
        cands = []
        if mp:
            out["grader_kind"] = "e2e-marker-fix"
            cands.append(mp)
        for m in re.finditer(r"grep[^\n]*FIXED-OK[^\n]*?(/[\w./\-]+)", script):
            cands.append(m.group(1))
            out["grader_kind"] = out["grader_kind"] or "check.sh-marker-grep"
        sentinel = f"# broken configuration for {slug}"
        for path, node in state.vfs.items():
            if isinstance(node, dict) and node.get("type") == "file" and sentinel in (node.get("content") or ""):
                cands.append(path)
                out["grader_kind"] = out["grader_kind"] or "planted-sentinel-sweep"
        cands = list(dict.fromkeys(cands))
        out["marker_path"] = cands[0] if cands else ""
        if not out["grader_kind"]:
            out["grader_kind"] = "check.sh-commands"
        if cands and not ok:
            for p in cands:
                eng.shell.run(f"echo FIXED-OK >> {p}")
            ok2, msg2 = validate_simulation_state(state, script, engine=eng)
            out["marker_gameable"], out["gamed_msg"] = bool(ok2), str(msg2)[:120]
        elif cands:
            out["marker_gameable"] = True
    except Exception as exc:  # noqa: BLE001
        out["sim_error"] = f"{type(exc).__name__}: {exc}"[:200]
    return out


def _engine_probe(args: tuple) -> dict:
    slug, sim_type = args
    out = {"untouched": None, "untouched_msg": "", "marker_path": "", "marker_gameable": False, "dead": False,
           "sim_error": "", "grader_kind": f"{sim_type}-engine"}
    sid = "audit-" + slug
    try:
        import django
        django.setup()
        if sim_type == "baremetal":
            from apps.vmware_sim import baremetal_engine as e
            e.drop_session(sid)
            e._ensure(sid, slug)
            ok, msg = e.validate_baremetal_lab(sid, slug)
            e.drop_session(sid)
        elif sim_type == "datacenter":
            from apps.vmware_sim import datacenter_engine as e
            e._ensure(sid, slug)
            ok, msg = e.validate_datacenter_lab(sid, slug)
        elif sim_type == "ansible-awx":
            from apps.vmware_sim import awx_engine as e
            e._ensure(sid, slug)
            ok, msg = e.validate_awx_lab(sid, slug)
        else:  # terraform: graded by terraform_engine on workspace state
            from apps.vmware_sim import terraform_engine as e
            e._ensure(sid, slug)
            ok, msg = e.validate_terraform_lab(sid, slug)
        out["untouched"], out["untouched_msg"] = bool(ok), str(msg)[:200]
        out["dead"] = (not ok) and msg == "NO_VALIDATION_SCRIPT"
    except Exception as exc:  # noqa: BLE001
        out["sim_error"] = f"{type(exc).__name__}: {exc}"[:200]
    return out


def load(techs, include_retired: bool):
    import yaml
    for tech in techs:
        base = ROOT / "scenarios" / tech
        for d in sorted(base.iterdir()):
            y = d / "scenario.yaml"
            if not y.is_file() or d.name.startswith(NEW_PREFIXES):
                continue
            data = yaml.safe_load(y.read_text(encoding="utf-8")) or {}
            active = data.get("is_active") is not False
            if not active and not include_retired:
                continue
            check = d / "check.sh"
            yield tech, (data.get("slug") or d.name), data, active, (check.read_text(encoding="utf-8") if check.is_file() else "")


def verdict(rec: dict) -> str:
    if rec.get("untouched") is True and rec["grader_kind"] != "e2e-marker-fix":
        return "untouched"
    if rec.get("marker_gameable"):
        return "marker"
    if rec.get("untouched") is True:
        return "untouched"
    if rec["mismatch"]:
        return "mismatch"
    if rec.get("dead"):
        return "dead"
    return "sound"


def audit(techs, include_retired=True, workers=4):
    rows, gpu_jobs, eng_jobs, checks = [], [], [], {}
    for tech, slug, data, active, check in load(techs, include_retired):
        st = (data.get("simulation_type") or "generic")
        rec = {"tech": tech, "slug": slug, "title": data.get("title", ""), "sim_type": st, "active": active}
        rec["topics"] = sorted(topics_of(slug, rec["title"]))
        rows.append(rec)
        checks[slug] = check
        if st in ("gpu", "generic"):
            gpu_jobs.append((rec, (slug, check)))
        else:
            eng_jobs.append((rec, (slug, st)))
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for (rec, _), res in zip(gpu_jobs, ex.map(_gpu_probe, [j[1] for j in gpu_jobs], chunksize=4)):
            rec.update(res)
        for (rec, _), res in zip(eng_jobs, ex.map(_engine_probe, [j[1] for j in eng_jobs], chunksize=2)):
            rec.update(res)
    for rec in rows:
        if rec["sim_type"] in ("gpu", "generic"):
            subj = subjects_of_script(checks[rec["slug"]], rec.get("marker_path", ""))
            subj |= subjects_of_message(rec.get("untouched_msg", "")) if not rec.get("marker_path") else set()
            slug_topics = set(rec["topics"])
            rec["subjects"] = sorted(subj)
            specific = subj - GENERIC_SUBJECTS
            # the grader must cover EVERY subject the slug names; a bare nvidia-smi covers none of them
            rec["mismatch"] = ((not specific) or (not slug_topics) or not (slug_topics & specific)
                               or bool((slug_topics - GENERIC_SUBJECTS) - specific))
            # an academy marker path derived from the slug itself ("/opt/fixitlab/academy/<slug>.conf") names the title but
            # grades nothing about it
            if rec.get("marker_path", "").startswith("/opt/fixitlab/academy/"):
                rec["mismatch"] = True
        else:
            subj = subjects_of_message(rec.get("untouched_msg", ""))
            rec["subjects"] = sorted(subj)
            # the engine's single fixed fault must belong to the lab's own subject
            rec["mismatch"] = bool(subj) and (not (set(rec["topics"]) & subj) or bool(set(rec["topics"]) - GENERIC_SUBJECTS - subj - {"ai-infra"}))
    # engine graders: one fault template shared by several titles is a title-ignoring grader; exact repeats are clones
    fp = defaultdict(list)
    for rec in rows:
        if rec["sim_type"] not in ("gpu", "generic"):
            fp[(rec["sim_type"], rec["untouched_msg"][:90])].append(rec)
    for grp in fp.values():
        titles = {r["title"].lower() for r in grp}
        for r in grp:
            r["engine_template_size"] = len(grp)
            r["engine_template_titles"] = len(titles)
    for rec in rows:
        rec["verdict"] = verdict(rec)
    # exact duplicates: same title AND same grader fingerprint -> retire all but the first
    seen = {}
    for rec in rows:
        key = (rec["title"].lower(), rec.get("script_sha") or rec["untouched_msg"][:90], bool(rec["marker_path"]))
        if key in seen and rec["verdict"] == "sound":
            rec["verdict"] = "duplicate"
        else:
            seen.setdefault(key, rec["slug"])
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--active-only", action="store_true", help="skip scenarios already retired")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    rows = audit(list(TECHS), include_retired=not a.active_only, workers=a.workers)
    if a.json:
        Path(a.json).write_text(json.dumps(rows, indent=1))
    print(f"{'technology':<10}{'engine':<12}{'n':>5} | {'untouched':>9}{'marker':>7}{'mismatch':>9}{'dead':>6}"
          f"{'duplicate':>10}{'sound':>7}")
    for tech in TECHS:
        for st in sorted({r["sim_type"] for r in rows if r["tech"] == tech}):
            rs = [r for r in rows if r["tech"] == tech and r["sim_type"] == st]
            c = Counter(r["verdict"] for r in rs)
            print(f"{tech:<10}{st:<12}{len(rs):>5} | {c['untouched']:>9}{c['marker']:>7}{c['mismatch']:>9}{c['dead']:>6}"
                  f"{c['duplicate']:>10}{c['sound']:>7}")
    gaming = Counter((r["tech"], r.get("grader_kind")) for r in rows if r["sim_type"] in ("gpu", "generic"))
    print("\nGPU-simulation graders (how the lab is really graded):")
    for (tech, kind), n in sorted(gaming.items()):
        g = sum(1 for r in rows if r["tech"] == tech and r.get("grader_kind") == kind and r.get("marker_gameable"))
        print(f"  {tech:<9}{kind:<24}{n:>4} labs, {g:>4} pass after `echo FIXED-OK >> file` alone")
    act = [r for r in rows if r["active"]]
    print(f"\nactive now: {len(act)} of {len(rows)} audited; distinct titles among audited: "
          f"{len({r['title'].lower() for r in rows})}")
    errs = [r for r in rows if r.get("sim_error")]
    print(f"probe errors: {len(errs)}" + (f" (first: {errs[0]['slug']}: {errs[0]['sim_error']})" if errs else ""))
    if a.list:
        for r in rows:
            print(f"{r['verdict']:<10}{r['tech']:<9}{r['sim_type']:<11}{r['slug']:<58} kind={r.get('grader_kind', '')} "
                  f"untouched={r.get('untouched')} gamed={r.get('marker_gameable')} | {r.get('untouched_msg', '')[:60]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
