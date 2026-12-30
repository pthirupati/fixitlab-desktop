#!/usr/bin/env python3
"""Prove that labs work, end to end through the app's own code paths.

    backend/.venv/bin/python tools/verify_labs.py --all --jobs 8            # every lab (takes a while)
    backend/.venv/bin/python tools/verify_labs.py --sample                  # a few per technology and kind
    backend/.venv/bin/python tools/verify_labs.py --slug lx-acl-shared-dir  # one or more labs

Scored labs must fail untouched and pass after their documented solution. Practice labs must start, answer the terminal and
console, understand their documented commands and refuse to score. Everything runs in a throwaway data directory
(``--work``, default build/labverify); exit status is non-zero when any lab fails.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"


def settings_env(data_dir: Path) -> dict:
    return {"FIXITLAB_DATA_DIR": str(data_dir), "DJANGO_SETTINGS_MODULE": "config.settings_desktop",
            "FIXITLAB_SCENARIOS_DIR": str(ROOT / "scenarios"), "FIXITLAB_LAB_RUNTIME": "simulation"}


def build_template(work: Path) -> Path:
    template = work / "template"
    if (template / "ready").exists():
        return template
    shutil.rmtree(template, ignore_errors=True)
    template.mkdir(parents=True)
    env = {**os.environ, **settings_env(template)}
    for args in (("migrate", "--noinput", "-v", "0"), ("seed_scenarios", "--dir", str(ROOT / "scenarios"), "-v", "0")):
        print(">>> manage.py", " ".join(args), flush=True)
        subprocess.run([sys.executable, "manage.py", *args], cwd=BACKEND, env=env, check=True, stdout=subprocess.DEVNULL)
    (template / "ready").touch()
    return template


def load_yaml() -> dict:
    import yaml
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    out = {}
    for path in sorted((ROOT / "scenarios").glob("*/*/scenario.yaml")):
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=loader)
        data["_tech"] = path.parts[-3]
        out[data["slug"]] = data
    return out


def sample(scenarios: dict, per_group: int) -> list[str]:
    groups = collections.defaultdict(list)
    for slug, d in scenarios.items():
        key = (d["_tech"], d.get("is_active", True), bool(d.get("coding_mode")), d.get("simulation_type"))
        groups[key].append(slug)
    return sorted(s for slugs in groups.values() for s in slugs[:per_group])


def worker(args) -> int:
    data = args.work / f"shard{args.shard[0]}"
    shutil.rmtree(data, ignore_errors=True)
    shutil.copytree(args.work / "template", data)
    os.environ.update(settings_env(data))
    sys.path.insert(0, str(BACKEND))
    import django
    django.setup()
    import logging
    logging.disable(logging.CRITICAL)
    from django.conf import settings
    assert settings.DESKTOP_MODE and str(settings.DATABASES["default"]["NAME"]).startswith(str(data))
    from apps.question_bank.models import Scenario
    from common import learner_sandbox
    # Coding labs are graded by running code; on macOS the app does that inside a sandbox, so verify the same way.
    if os.environ.get("FIXITLAB_LEARNER_ROUTE") == "wasm":
        assert settings.LEARNER_CODE_SANDBOX and learner_sandbox.portable(), "the WebAssembly sandbox is not active"
    else:
        assert settings.LEARNER_CODE_SANDBOX and learner_sandbox.available(), "learner sandbox is not active"
    from desktop.views import ensure_local_user
    from tests.labsim import harness, providers, practice

    harness.prepare()
    seen = harness.record_changes() if os.environ.get("FIXITLAB_RECORD_CHANGES") else None
    scenarios = load_yaml()
    wanted = json.loads((args.work / "wanted.json").read_text())
    mine = wanted[args.shard[0]::args.shard[1]]
    scored = {s: d for s, d in scenarios.items() if d.get("is_active", True)}
    solutions = providers.collect(scored)
    runner = harness.Runner(ensure_local_user())
    rows = {r.slug: r for r in Scenario.objects.filter(slug__in=mine).select_related("technology")}
    out = args.work / f"result{args.shard[0]}.jsonl"
    with out.open("w") as fh:
        for slug in mine:
            began = time.time()
            scenario = rows.get(slug)
            if scenario is None:
                result = {"slug": slug, "tech": scenarios[slug]["_tech"], "failures": ["not in the catalog"]}
            elif scenario.is_practice:
                result = practice.run(runner, scenario, scenarios[slug])
            else:
                result = runner.run_scored(scenario, solutions.get(slug))
            if seen is not None:
                result["changes"] = sorted(seen)
                seen.clear()
            result["seconds"] = round(time.time() - began, 2)
            fh.write(json.dumps(result) + "\n")
            fh.flush()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--sample", action="store_true")
    ap.add_argument("--per-group", type=int, default=1)
    ap.add_argument("--scored", action="store_true", help="only scored labs")
    ap.add_argument("--practice", action="store_true", help="only practice labs")
    ap.add_argument("--tech", action="append")
    ap.add_argument("--slug", action="append")
    ap.add_argument("--coding", action="store_true", help="only scored labs that run learner code (coding and Python project labs)")
    ap.add_argument("--route", choices=("native", "wasm"), default="native",
                    help="wasm: run learner code in the WebAssembly sandbox even where the system sandbox works")
    ap.add_argument("--part", type=int, nargs=2, metavar=("I", "N"), help="run the I-th of N equal parts (I from 0)")
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    ap.add_argument("--work", type=Path, default=ROOT / "build" / "labverify")
    ap.add_argument("--reseed", action="store_true")
    ap.add_argument("--record-changes", action="store_true",
                    help="permit change-controlled actions and record them (input of tools/build_change_steps.py)")
    ap.add_argument("--shard", type=int, nargs=2, help=argparse.SUPPRESS)
    args = ap.parse_args()
    args.work = args.work.resolve()
    if args.shard:
        return worker(args)

    # Windows consoles and pipes default to a legacy code page that cannot print every lab's text. This covers only the
    # standard streams of this tool and its children; files still have to name their encoding.
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if args.route == "wasm":
        os.environ["FIXITLAB_LEARNER_ROUTE"] = "wasm"  # inherited by the workers

    scenarios = load_yaml()
    if args.slug:
        wanted = args.slug
    elif args.sample:
        wanted = sample(scenarios, args.per_group)
    elif args.all or args.tech or args.scored or args.practice or args.coding:
        wanted = sorted(scenarios)
    else:
        ap.error("choose --all, --sample, --tech, --scored, --practice, --coding or --slug")
    if args.tech:
        wanted = [s for s in wanted if scenarios[s]["_tech"] in args.tech]
    if args.coding:
        wanted = [s for s in wanted if scenarios[s].get("is_active", True) and (
            scenarios[s].get("coding_mode") or str(scenarios[s].get("simulation_type", "")).startswith("sim-python")
            or s.startswith("sim-python"))]
    if args.scored:
        wanted = [s for s in wanted if scenarios[s].get("is_active", True)]
    if args.practice:
        wanted = [s for s in wanted if not scenarios[s].get("is_active", True)]
    if args.part:
        wanted = wanted[args.part[0]::args.part[1]]

    if args.record_changes:
        os.environ["FIXITLAB_RECORD_CHANGES"] = "1"  # inherited by the workers
    args.work.mkdir(parents=True, exist_ok=True)
    if args.reseed:
        shutil.rmtree(args.work / "template", ignore_errors=True)
    build_template(args.work)
    (args.work / "wanted.json").write_text(json.dumps(wanted))
    jobs = min(args.jobs, len(wanted)) or 1
    began = time.time()
    procs = []
    for i in range(jobs):
        log = (args.work / f"worker{i}.log").open("w")
        procs.append(subprocess.Popen([sys.executable, __file__, "--work", str(args.work), "--shard", str(i), str(jobs)],
                                      stdout=log, stderr=subprocess.STDOUT))
    codes = [p.wait() for p in procs]
    results = []
    for i in range(jobs):
        path = args.work / f"result{i}.jsonl"
        if path.exists():
            results += [json.loads(x) for x in path.read_text().splitlines()]
        shutil.rmtree(args.work / f"shard{i}", ignore_errors=True)
    (args.work / "results.json").write_text(json.dumps(results, indent=1))

    bad = [r for r in results if r["failures"]]
    by_tech = collections.defaultdict(lambda: [0, 0])
    for r in results:
        by_tech[r["tech"]][0] += 1
        by_tech[r["tech"]][1] += bool(r["failures"])
    for tech, (n, f) in sorted(by_tech.items()):
        print(f"{tech:24} run {n:5}  failed {f:4}")
    scored = [r for r in results if r.get("scored")]
    print(f"labs wanted {len(wanted)}, run {len(results)}, passed {len(results) - len(bad)}, failed {len(bad)} "
          f"(scored {len(scored)}, practice {len(results) - len(scored)}) in {time.time() - began:.0f}s")
    for r in bad[:40]:
        why = r["failures"][0]
        if len(why) > 520:  # the end of a traceback names the cause
            why = f"{why[:220]} ... {why[-300:]}"
        print(f"  FAIL {r['slug']}: {why}")
    print("full results:", args.work / "results.json")
    if any(codes) or len(results) != len(wanted):
        print("some workers did not finish; see", args.work / "worker*.log")
        return 2
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
