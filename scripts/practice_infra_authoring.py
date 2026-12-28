#!/usr/bin/env python3
"""Turn the practice labs of the infrastructure and data technologies into graded two-ticket labs.

Each lab gets a unique pair of already-graded faults from the same engine (or the same SQL / Python runtime). Engine pairs
are recorded in backend/apps/vmware_sim/practice_composites.json, which the engines load; coding pairs are composed into the
scenario's own workspace. A lab's pair is chosen once and kept, so a rerun only regenerates the same files.

  backend/.venv/bin/python scripts/practice_infra_authoring.py [--pairs DIR] [--tech netapp ...]

``--pairs`` points at the screener output (pairs_<engine>.json / pairs_code.json: pairs proven to fail untouched and pass
after both reference fixes); it is only needed for labs that have no pair yet. Prove the result with tools/verify_labs.py.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SCEN = ROOT / "scenarios"
TABLE = ROOT / "backend" / "apps" / "vmware_sim" / "practice_composites.json"
sys.path.insert(0, str(ROOT / "scripts"))
import practice_infra_lib as lib  # noqa: E402

FAMILY = "practice_composite"
TECHS = ["netapp", "dellemc", "commvault", "datacenter", "baremetal", "gpu", "ai-infra", "ai-ml", "database", "mysql",
         "postgresql", "sqlite"]
CODE = {"ai-ml", "database", "mysql", "postgresql", "sqlite"}
LEVEL = {"easy": 1, "medium": 2, "hard": 3, "expert": 4}
STOP = {"lab", "set", "academy", "learn", "build", "operate", "troubleshoot", "production", "security", "automation",
        "observability", "backup", "integration", "the", "and", "for", "with", "sim", "fix"}


def _lit(dumper, data):
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|" if "\n" in data else None)


class Dumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


Dumper.add_representer(str, _lit)


def load():
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    out = {}
    for path in sorted(SCEN.glob("*/*/scenario.yaml")):
        d = yaml.load(path.read_text(encoding="utf-8"), Loader=loader)
        d["_path"], d["_tech"] = path, path.parts[-3]
        out[d["slug"]] = d
    return out


def clean(text) -> str:
    """Drop leftover marker-file instructions (the console checks replaced them)."""
    text = str(text or "")
    if "FIXED-OK" in text:
        text = " ".join(s for s in re.split(r"(?<=[.;])\s+", text) if "FIXED-OK" not in s)
    return text.strip()


def sections(desc: str) -> dict:
    parts = re.split(r"\b(CONTEXT|IMPACT|ENVIRONMENT|SYMPTOM / STARTING STATE|SYMPTOM|OBJECTIVE|TASK|TASKS|RULES|VERIFY|LIMITATIONS|SCOPE):", desc or "")
    out = {k.split(" ")[0]: clean(v) for k, v in zip(parts[1::2], parts[2::2])}
    if not out:
        out["CONTEXT"] = clean(desc)
    return out


def words(text) -> set:
    return {w.rstrip("s") for w in re.findall(r"[a-z]{3,}", str(text).lower()) if w not in STOP}


def topic(d) -> str:
    t = re.sub(r"^academy-[a-z-]+?-\d{3}-[a-z]+-", "", d["slug"])
    return re.sub(r"-\d+$", "", t).replace("-", " ")


# ── choosing pairs ───────────────────────────────────────────────────────────

def candidates(tech: str, sc: dict, pairs_dir: Path) -> list[tuple]:
    """[(engine, part, part[, part])] proven by the screeners and suitable for this technology."""
    def proven(name, key="good"):
        path = pairs_dir / f"pairs_{name}.json"
        return [tuple(p) for p in json.loads(path.read_text()).get(key, [])] if path.exists() else []

    if tech in CODE:
        data = json.loads((pairs_dir / "pairs_code.json").read_text())
        return [("code", *p) for p in data.get(tech, {}).get("good", [])]
    modules = [("bm_modules", *p) for p in proven("bm_modules")]
    gpu = [("gpu", *p) for p in proven("gpu") + proven("gpu", "triples")]
    if tech == "baremetal":
        return modules
    if tech == "ai-infra":
        return gpu + modules + [("awx", *p) for p in proven("awx")]
    if tech == "gpu":
        return gpu
    return [(tech, *p) for p in proven(tech)]


def part_words(engine: str, part: str, sc: dict) -> set:
    if engine == "bm_modules":
        m = bm_modules()[part]
        return words(f"{part} {m.title} {m.learn}")
    d = sc[part]
    return words(f"{part} {d['title']} {' '.join(map(str, d.get('tags') or []))}")


def choose(lab: dict, cands: list, sc: dict, used: set, usage: collections.Counter):
    want = words(topic(lab))
    cache: dict = {}
    best, best_key = None, None
    for eng, *parts in cands:
        if frozenset(parts) in used or (eng == "awx" and "awx" not in lab["slug"]):
            continue
        hit: set = set()
        for p in parts:
            if p not in cache:
                cache[p] = part_words(eng, p, sc)
            hit |= cache[p]
        load = sum(usage[p] ** 2 for p in parts) / len(parts)
        score = 12 * len(want & hit) - load - 400 * (len(parts) - 2)     # pairs first, triples when pairs run out
        if eng == "awx":
            score += 10_000      # a slug with "awx" in it is served by the AWX console
        key = (score, hashlib.sha1(f"{lab['slug']}{''.join(parts)}".encode()).hexdigest())
        if best_key is None or key > best_key:
            best, best_key = (eng, *parts), key
    return best


_BM = None


def bm_modules() -> dict:
    global _BM
    if _BM is None:
        setup_django()
        from apps.vmware_sim import baremetal_labs_modules
        _BM = baremetal_labs_modules.MODULES
    return _BM


def setup_django() -> None:
    sys.path.insert(0, str(ROOT / "backend"))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings_desktop")
    os.environ.setdefault("FIXITLAB_DATA_DIR", tempfile.mkdtemp(prefix="fixitlab-authoring-"))
    import django
    django.setup()


# ── writing a lab ────────────────────────────────────────────────────────────

def hint_list(parts: list) -> list:
    def texts(d):
        hs = [h.get("content", "") if isinstance(h, dict) else str(h) for h in d.get("hints") or []]
        hs = [clean(re.sub(r"^\s*(ORIENT|APPROACH|WHICH TOOL|NARROW DOWN|NEAR-SOLUTION|Where to look|Step by step|Full solution)\s*[-:]\s*", "", h)) for h in hs]
        return [h for h in hs if h] or [clean(d.get("summary") or d["title"])]

    all_ = [texts(d) for d in parts]
    mid = lambda h: h[len(h) // 2] if len(h) < 4 else h[2]
    every = lambda fn, order=None: " ".join(f"Ticket {'ABC'[n]}: {fn(n)}" for n in (order or range(len(parts))))
    goals = lambda n: clean(parts[n].get("summary") or parts[n]["title"]) + " (" + "; ".join(map(clean, parts[n].get("objectives") or [])) + ")."

    def final(n):
        sol = parts[n].get("solution")
        said = [clean(c) for c in (sol.get("commands_run") or [])] if isinstance(sol, dict) else []
        said = [c for c in said if c and c not in all_[n][-1] and c != "bash check.sh"]
        return all_[n][-1] + (" Actions: " + " ; ".join(said) if said else "")
    last_first = list(range(len(parts)))[::-1]
    # every hint speaks about every ticket, so each lab's ladder is specific to its own combination of faults
    out = [f"{len(parts)} separate tickets are open; read every symptom before changing anything. Where to look. " + every(lambda n: all_[n][0]),
           "What has to be true when you are done. " + every(goals),
           "Approach. " + every(lambda n: mid(all_[n]) if n == 0 else all_[n][0]),
           "Approach, the other side. " + every(lambda n: mid(all_[n]), last_first),
           "Near-solution. " + every(final)]
    return [{"order": i + 1, "cost": (0, 10, 25, 40, 60)[i], "content": t} for i, t in enumerate(out)]


def description(parts: list, code: bool) -> str:
    secs = [sections(d.get("description")) for d in parts]

    def pick(s, *keys):
        return " ".join(s[k] for k in keys if s.get(k))

    envs = list(dict.fromkeys(e for e in (pick(s, "ENVIRONMENT") for s in secs) if e))
    where = ("All tickets live in one workspace: the entry file holds a clearly marked block for each, and the read-only "
             "files of each ticket are applied before it." if code else
             "All tickets are open on the same system at the same time, and every one must be closed in this one session.")
    blocks = [f"CONTEXT: The on-call queue holds {len(parts)} tickets for you. {where}"]
    for tag, d, s in zip("ABC", parts, secs):
        blocks.append(f"TICKET {tag} ({d['title']}): " + pick(s, "CONTEXT", "IMPACT", "SYMPTOM"))
    if envs:
        blocks.append("ENVIRONMENT: " + " ".join(envs))
    blocks.append("OBJECTIVE: " + " ".join(f"{t}: {pick(s, 'OBJECTIVE') or clean(d.get('summary') or d['title'])}" for t, d, s in zip("ABC", parts, secs)))
    rules = "".join(f"{t}: {pick(s, 'RULES')} " for t, s in zip("ABC", secs) if s.get("RULES"))
    blocks.append(f"RULES: {rules}Fixing one ticket must not undo another; the check verifies them all together.")
    limits = list(dict.fromkeys(x for x in (pick(s, "LIMITATIONS") for s in secs) if x))
    if limits:
        blocks.append("LIMITATIONS: " + " ".join(limits))
    return "\n\n".join(blocks)


def merged(parts, key):
    return list(dict.fromkeys([clean(x) for d in parts for x in d.get(key) or [] if clean(x)]))


def build(lab: dict, parts: list, spec: dict | None) -> dict:
    a = parts[0]
    out = {k: v for k, v in a.items() if not k.startswith("_") and k not in ("guided_mode", "is_active", "retired_reason", "coding_spec")}
    for key in ("slug", "technology", "category", "is_free", "xp_reward", "linked_tutorial", "tags", "jira_priority"):
        if key in lab:
            out[key] = lab[key]
    hard = max((*[d.get("difficulty") for d in parts], lab.get("difficulty")), key=lambda x: LEVEL.get(x, 0))
    tagged = list(zip("ABC", parts))
    out.update({
        "title": " / ".join(d["title"] for d in parts),
        "difficulty": hard,
        "graded_family": FAMILY,
        "time_limit": min(3600, sum(int(d.get("time_limit") or 900) for d in parts)),
        "estimated_minutes": min(60, sum(int(d.get("estimated_minutes") or 15) for d in parts)),
        "description": description(parts, spec is not None),
        "summary": f"{len(parts)} tickets at once: " + " ".join(f"{t}: {clean(d.get('summary') or d['title'])}" for t, d in tagged),
        "initial_state": " ".join(f"{t}: {clean(d.get('initial_state'))}" for t, d in tagged),
        "objectives": merged(parts, "objectives"),
        "hints": hint_list(parts),
        "what_you_will_learn": merged(parts, "what_you_will_learn") or [d["title"] for d in parts],
        "prerequisites": merged(parts, "prerequisites") or ["Basic familiarity with the console"],
        "solution_explanation": "\n\n".join(f"Ticket {t} ({d['title']}): {clean(d.get('solution_explanation'))}" for t, d in tagged),
    })
    limits = merged(parts, "limitations")
    if limits:
        out["limitations"] = limits
    sols = [s if isinstance(s, dict) else {"summary": str(s or "")} for s in (d.get("solution") for d in parts)]
    out["solution"] = {"summary": " ".join(f"{t}: {clean(s.get('summary'))}" for t, s in zip("ABC", sols)),
                       "files_changed": list(dict.fromkeys(f for s in sols for f in s.get("files_changed") or [])),
                       "commands_run": [clean(c) for s in sols for c in s.get("commands_run") or [] if clean(c)],
                       "reference_docs": next((s["reference_docs"] for s in sols if s.get("reference_docs")), "")}
    tasks = [dict(t) for d in parts for t in d.get("tasks") or []]
    for n, t in enumerate(tasks, 1):
        t["id"] = f"task_{n}"
        for k in ("title", "description", "background"):
            if k in t:
                t[k] = clean(t[k])
    if tasks:
        out["tasks"] = tasks
    else:
        out.pop("tasks", None)
    for key in ("consoles", "appears_in"):
        both = list(dict.fromkeys(x for d in parts for x in d.get(key) or []))
        if both:
            out[key] = both
    servers = {s["id"]: s for d in reversed(parts) for s in d.get("lab_servers") or []}
    if servers:
        out["lab_servers"] = list(servers.values())
    if spec is not None:
        if any(f["path"].startswith("ticket_") for f in spec["files"]) and not any(f["path"] == "schema.sql" for f in spec["files"]):
            out = _prose(out)
        out["coding_mode"] = True
        out["coding_spec"] = spec
    return out


def _prose(value):
    if isinstance(value, str):
        return lib.ticket_prose(value)
    if isinstance(value, list):
        return [_prose(v) for v in value]
    if isinstance(value, dict):
        return {k: _prose(v) for k, v in value.items()}
    return value


def bm_part(key: str, template: dict) -> dict:
    """A module described in the shape of a single-fault scenario, so the same writer can combine it."""
    m = bm_modules()[key]
    return {"title": f"{m.host}: {m.title}", "summary": m.symptom, "difficulty": "medium", "time_limit": 600, "estimated_minutes": 10,
            "description": (f"SYMPTOM: {m.symptom} OBJECTIVE: {'; '.join(t[1] for t in m.tasks)}. RULES: Work only on {m.host}. "
                            "ENVIRONMENT: A MAAS 3.x rack in the bare-metal console; keep-01 is a healthy machine that is not yours to change. "
                            "LIMITATIONS: A training model of MAAS, IPMI and a server rack, not real hardware."),
            "initial_state": m.symptom, "objectives": [t[1] for t in m.tasks],
            "hints": [{"content": m.look}, {"content": m.approach}, {"content": m.approach}, {"content": m.solution}],
            "what_you_will_learn": [m.learn], "prerequisites": ["Basic server hardware and PXE concepts"],
            "solution": {"summary": m.solution, "files_changed": [], "commands_run": [m.solution],
                         "reference_docs": template.get("linked_tutorial") or "bare-metal-datacenter-zero-hero"},
            "solution_explanation": f"{m.approach} {m.solution}",
            "tasks": [{"id": tid, "title": text, "description": hint,
                       "background": m.learn, "validation": {"type": "custom_script", "script": "check.sh", "error_message": hint}}
                      for tid, text, hint, _pred in m.tasks]}


BM_RUNTIME = ("scenario_type", "lab_mode", "simulation_type", "infrastructure_type", "max_score", "consoles", "lab_servers",
              "environment", "dual_terminal", "cross_technology", "vmware_link")


def references(sc: dict) -> dict:
    setup_django()
    from tests.labsim import providers
    refs = {s: data for s, _src, data in providers._code_recipes(sc)}
    scored = {s: d for s, d in sc.items() if d.get("is_active", True) and d.get("graded_family") != FAMILY}
    audit = providers._mod("coding_lab_audit")
    own = providers._mod("build_coding_labs")
    for slug, d in scored.items():
        if d.get("coding_mode") and slug not in refs:
            found = audit.reference_for(slug, d["_tech"], d.get("coding_spec") or {})
            if found:
                refs[slug] = found
    for tech in own.techs():
        for item in own.load(tech):
            if item["slug"] in scored:
                refs[item["slug"]] = own.reference_files(tech, item)
    return refs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pairs", type=Path)  # netapp/dellemc/commvault/datacenter: see scripts/retopic_composites.py
    ap.add_argument("--tech", action="append", choices=TECHS)
    args = ap.parse_args()
    sc = load()
    table = json.loads(TABLE.read_text()) if TABLE.exists() else {}
    refs = None
    used = {frozenset(e["parts"]) for e in table.values()}
    usage = collections.Counter(p for e in table.values() for p in e["parts"])
    changed = 0
    for tech in args.tech or TECHS:
        if tech in ("netapp", "dellemc", "commvault", "datacenter"):
            continue        # paired by slug topic: scripts/retopic_composites.py
        labs = [d for d in sc.values() if d["_tech"] == tech and (d.get("is_active") is False or d.get("graded_family") == FAMILY)]
        cands = None
        done = missing = 0
        for lab in labs:
            slug = lab["slug"]
            entry = table.get(slug)
            if entry is None:
                if args.pairs is None:
                    missing += 1
                    continue
                cands = candidates(tech, sc, args.pairs) if cands is None else cands
                found = choose(lab, cands, sc, used, usage)
                if found is None:
                    missing += 1
                    continue
                eng, *chosen = found
                used.add(frozenset(chosen))
                usage.update(chosen)
                entry = table[slug] = {"engine": eng, "parts": list(chosen)}
            if any(p.startswith("topic:") for p in entry["parts"]):    # written by scripts/practice_topic_authoring.py
                done += 1
                continue
            spec = None
            if entry["engine"] in ("bm_modules", "gpu"):      # written by scripts/topic_faults_authoring.py
                done += 1
                continue
            if entry["engine"] == "bm_modules":
                base = sc["bm-rack-services-down"]
                template = {**{k: base[k] for k in BM_RUNTIME if k in base}, "_path": base["_path"], "slug": base["slug"]}
                parts = [bm_part(k, base) for k in entry["parts"]]
                parts[0] = {**template, **parts[0]}
            else:
                parts = [sc[p] for p in entry["parts"]]
            if entry["engine"] == "code":
                refs = references(sc) if refs is None else refs
                spec, reference = lib.compose(*[lib.part_info(p, refs[p["slug"]]) for p in parts])
            a = parts[0]
            data = build(lab, parts, spec)
            if spec is not None:            # the last hint carries the whole reference solution, one block per edited file
                data["hints"][-1]["content"] += "".join(f"\n\nReference solution ({path}):\n{text.rstrip()}\n"
                                                      for path, text in reference.items())
            entry["title"], entry["ticket"] = data["title"], data["summary"]
            text = yaml.dump(data, Dumper=Dumper, sort_keys=False, allow_unicode=True, width=110)
            stub = (a["_path"].parent / "check.sh")
            path = lab["_path"]
            if path.read_text(encoding="utf-8") != text:
                path.write_text(text, encoding="utf-8")
                changed += 1
            if stub.exists():
                check = path.parent / "check.sh"
                body = stub.read_text(encoding="utf-8").replace(a["slug"], slug)
                if not check.exists() or check.read_text(encoding="utf-8") != body:
                    check.write_text(body, encoding="utf-8")
                    check.chmod(0o755)
                    changed += 1
            done += 1
        print(f"{tech:11} labs {len(labs):4}  written {done:4}  without a pair {missing}")
    TABLE.write_text(json.dumps(table, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print("files changed:", changed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
