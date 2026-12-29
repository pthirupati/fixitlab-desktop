#!/usr/bin/env python3
"""Type every command a lab documents into that lab's own terminal and list the ones it does not understand.

    python tools/audit_commands_b.py --jobs 4                     # every lab of the technologies of half b
    python tools/audit_commands_b.py --tech openstack --part 0 4
    python tools/audit_commands_b.py --slug devops-lab-1

Labs that are graded by running code (the editor labs) have no commands to type and are counted as such. The exit status
is non-zero when a command fails that is not listed in ``tools/command_audit_b_known.txt``.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
KNOWN = ROOT / "tools" / "command_audit_b_known.txt"
sys.path.insert(0, str(ROOT / "tools"))

import command_extract_b as extract  # noqa: E402
import verify_labs  # noqa: E402

# What a program, shell or simulator prints when it did not understand what was typed.
NOT_UNDERSTOOD = re.compile("|".join((
    r"command not found", r"not recognized as", r"unknown (command|subcommand|flag|option|shorthand flag|action)",
    r"unrecognized (command|subcommand|option|arguments?|primitive)", r"invalid choice", r"invalid option",
    r"illegal option", r"no such (command|option|subcommand)",
    r"not (yet )?(supported|implemented|simulated|modelled|modeled|available) (in|by) (this|the) "
    r"(lab|simulator|simulation|terminal|console|practice)",
    r"(is|are) not (yet )?(simulated|modelled|modeled|implemented)",
    r"is not (a|an) [\w.-]+ command", r"is not in the '", r"misspelled or not recognized",
    r": OK \(", r"\A[^\n]*\(simulated\)[^\n]*\s*\Z", r"command completed \(lab\)", r"package \(lab\)",
    r"^(ansible\S*|virsh|nmcli|rpm)\b.*: OK$", r"Traceback \(most recent call last\)", r"internal error \(",
)), re.IGNORECASE | re.MULTILINE)
# A program that reads more input would swallow the next command: leave it before going on.
LEAVE = ("\x03", "exit")


def unknown(command: str, output: str) -> bool:
    if command.split()[0] in ("python", "python3", "pytest"):  # a traceback is the program's own, often the symptom
        output = output.replace("Traceback (most recent call last)", "")
    if command.split()[0] in ("cat", "grep", "sed", "tail", "head", "journalctl", "systemctl", "awk", "find", "ls"):
        # their output is the lab's own files and logs, which may quote any of the phrases
        return bool(re.search(r"^(\S+: )?(command not found|invalid option|unrecognized option|unknown option)|: command not found",
                              output, re.M))
    return bool(NOT_UNDERSTOOD.search(output))


def type_all(runner, sid, lines: list[str]):
    """[(line, what it printed)], reopening the terminal after a command that does not give the prompt back."""
    from tests.labsim.harness import Terminal

    async def go():
        out, term = [], None
        for line in lines:
            if term is None:
                term = Terminal(runner.user, sid)
                await term.open()
            term.n += 1
            for part in line.split("\n"):
                await term.ws.send_json_to({"input": part + "\r"})
            marker = f"FXL-{term.n}-END"
            await term.ws.send_json_to({"input": f"echo FXL''-{term.n}-END\r"})
            raw = await term._read(marker, quiet=3.0)
            said = raw.split("echo FXL''-")[0]
            if line.split("\n")[0][:20] in said.split("\n", 1)[0] and "\n" in said:  # the echo, after the prompt
                said = said.split("\n", 1)[1]
            out.append((line, said))
            if marker not in raw:
                for text in LEAVE:
                    await term.ws.send_json_to({"input": text + "\r"})
                await term.close()
                term = None
        if term is not None:
            await term.close()
        return out

    return runner.loop.run_until_complete(go())


def audit(runner, scenario, data: dict) -> dict:
    from apps.labs import shown_solution
    from tests.labsim import practice

    result = {"slug": scenario.slug, "tech": data["_tech"], "commands": [], "placeholders": [], "failures": [], "error": ""}
    if scenario.coding_mode:
        result["coding"] = True
        return result
    shown = shown_solution.render(scenario, scenario.solution_explanation)
    found = extract.commands(data, shown)
    result["placeholders"] = [c for c, _ in found if extract.is_placeholder(c)]
    typed = [(c, w) for c, w in found if not extract.is_placeholder(c)]
    if not typed:
        return result
    sid = None
    try:
        sid = runner.start(scenario, result)
        if not sid:
            result["error"] = "; ".join(result["failures"])
            result["failures"] = []
            return result
        said = practice.printed(runner.terminal(sid, ["echo fxl-alive"])[1][1], "echo fxl-alive")
        if practice.POWERED_OFF in said:
            practice.power_on(runner, sid)
            runner.terminal(sid, ["echo wake", "echo fxl-alive"])
        outputs = dict(type_all(runner, sid, [c for c, _ in typed]))
        for command, where in typed:
            output = outputs.get(command, "")
            row = {"command": command, "where": where, "output": output[:400], "ok": not unknown(command, output)}
            result["commands"].append(row)
            if not row["ok"]:
                result["failures"].append(command)
    except Exception as exc:  # noqa: BLE001 - one lab must not stop the audit
        tail = traceback.extract_tb(exc.__traceback__)[-1]
        result["error"] = f"{type(exc).__name__}: {str(exc)[:200]} [{tail.filename.split('/')[-1]}:{tail.lineno}]"
    finally:
        if sid:
            runner.stop(sid)
    return result


def worker(args) -> int:
    data_dir = args.work / f"shard{args.shard[0]}"
    shutil.rmtree(data_dir, ignore_errors=True)
    shutil.copytree(args.work / "template", data_dir)
    os.environ.update(verify_labs.settings_env(data_dir))
    sys.path.insert(0, str(BACKEND))
    import django
    django.setup()
    import logging
    logging.disable(logging.CRITICAL)
    from django.conf import settings
    assert settings.DESKTOP_MODE and str(settings.DATABASES["default"]["NAME"]).startswith(str(data_dir))
    from apps.question_bank.models import Scenario
    from desktop.views import ensure_local_user
    from tests.labsim import harness

    harness.prepare()
    scenarios = verify_labs.load_yaml()
    mine = json.loads((args.work / "wanted.json").read_text())[args.shard[0]::args.shard[1]]
    runner = harness.Runner(ensure_local_user())
    rows = {r.slug: r for r in Scenario.objects.filter(slug__in=mine).select_related("technology")}
    with (args.work / f"result{args.shard[0]}.jsonl").open("w", encoding="utf-8") as fh:
        for slug in mine:
            row = rows.get(slug)
            result = audit(runner, row, scenarios[slug]) if row else {
                "slug": slug, "tech": scenarios[slug]["_tech"], "commands": [], "placeholders": [], "failures": [],
                "error": "not in the catalog"}
            fh.write(json.dumps(result) + "\n")
            fh.flush()
    return 0


def known_failures() -> set[tuple[str, str]]:
    if not KNOWN.exists():
        return set()
    lines = KNOWN.read_text(encoding="utf-8").splitlines()
    return {tuple(x.split("\t", 1)) for x in lines if x and not x.startswith("#")}


def report(results: list[dict]) -> int:
    known = known_failures()
    table = collections.defaultdict(collections.Counter)
    by_program = collections.defaultdict(list)
    new = []
    for r in results:
        t = table[r["tech"]]
        t["labs"] += 1
        t["coding"] += bool(r.get("coding"))
        t["typed"] += len(r["commands"])
        t["failed"] += len(r["failures"])
        t["labs_failing"] += bool(r["failures"])
        t["placeholders"] += len(r["placeholders"])
        t["errors"] += bool(r["error"])
        for row in r["commands"]:
            if not row["ok"]:
                key = (r["tech"], " ".join(row["command"].split()[:3]))
                by_program[key].append((r["slug"], row["command"], row["output"]))
                if (r["slug"], row["command"].split("\n")[0]) not in known:
                    new.append((r["slug"], row["command"]))
    columns = ("labs", "coding", "typed", "failed", "labs_failing", "placeholders", "errors")
    print(f"{'technology':24}" + "".join(f"{c:>14}" for c in columns))
    total = collections.Counter()
    for tech, t in sorted(table.items()):
        total.update(t)
        print(f"{tech:24}" + "".join(f"{t[c]:14}" for c in columns))
    print(f"{'TOTAL':24}" + "".join(f"{total[c]:14}" for c in columns))
    print("\nFailing commands, most affected labs first:")
    for (tech, head), hits in sorted(by_program.items(), key=lambda kv: -len({h[0] for h in kv[1]}))[:150]:
        slug, command, output = hits[0]
        print(f"  {len({h[0] for h in hits}):4} labs  {tech}: {command[:100]!r}  [{slug}]\n            {' '.join(output.split())[:200]}")
    for r in [r for r in results if r["error"]][:20]:
        print(f"  ERROR {r['slug']}: {r['error']}")
    if new:
        print(f"\n{len(new)} failing command(s) are not in {KNOWN.name}:")
        for slug, command in new[:60]:
            print(f"  {slug}\t{command[:160]}")
    return 1 if new else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tech", action="append")
    ap.add_argument("--slug", action="append")
    ap.add_argument("--part", type=int, nargs=2, metavar=("I", "N"))
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    ap.add_argument("--work", type=Path, default=ROOT / "build" / "cmdaudit_b")
    ap.add_argument("--report", type=Path, nargs="+", help="only summarise result files of earlier runs")
    ap.add_argument("--shard", type=int, nargs=2, help=argparse.SUPPRESS)
    args = ap.parse_args()
    args.work = args.work.resolve()
    if args.shard:
        return worker(args)
    if args.report:
        return report([json.loads(x) for p in args.report for x in p.read_text(encoding="utf-8").splitlines()])

    scenarios = verify_labs.load_yaml()
    techs = set(args.tech or extract.TECHNOLOGIES)
    wanted = args.slug or sorted(s for s, d in scenarios.items() if d["_tech"] in techs)
    if args.part:
        wanted = wanted[args.part[0]::args.part[1]]
    args.work.mkdir(parents=True, exist_ok=True)
    verify_labs.build_template(args.work)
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
            results += [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
        shutil.rmtree(args.work / f"shard{i}", ignore_errors=True)
    (args.work / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in results), encoding="utf-8")
    status = report(results)
    print(f"audited {len(results)} of {len(wanted)} labs in {time.time() - began:.0f}s; full results: {args.work / 'results.jsonl'}")
    if any(codes) or len(results) != len(wanted):
        print("some workers did not finish; see", args.work / "worker*.log")
        return 2
    return status


if __name__ == "__main__":
    sys.exit(main())
