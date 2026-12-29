#!/usr/bin/env python3
"""Measure what each tutorial is missing and write docs/TUTORIAL-GAPS-infra.md.

    python3 tools/measure_tutorial_gaps.py [--data DIR] [--baseline DIR] [--out FILE]

Reads the generated website data only (standard library). Text repeated across five or
more tutorials, after the tutorial's own title and topic are blanked out, is template
text and does not count towards anything. The checks are heuristics: they say whether
material of a kind is present, not whether it is good.
"""
from __future__ import annotations

import argparse
import collections
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOPICS = ("GPU", "AMD GPU", "AI Infrastructure", "AI Engineering", "AI & Agents", "AI/ML", "Kubernetes", "Docker",
          "Containerd", "Podman", "Linux", "RHEL Linux", "Bash", "Windows", "VMware", "OpenStack", "Bare Metal", "MAAS",
          "Datacenter", "NetApp", "Dell EMC", "Commvault", "Networking", "Cisco", "VyOS", "Nmap", "Wireshark", "AWS",
          "Azure", "GCP", "Terraform")
LEVELS = ("beginner", "intermediate", "advanced", "expert", "enterprise")
CHECKS = (("concept", "Concept and why"), ("arch", "Architecture"), ("diagram", "Diagram"), ("example", "Worked example"),
          ("output", "Commands with output"), ("failures", "Troubleshooting"), ("real", "Real-world use"),
          ("quiz", "Quiz"))
REPEATED = 5
FENCE = re.compile(r"(```.*?```)", re.S)


def blocks(body: str) -> list[str]:
    """Paragraphs and whole fenced blocks."""
    out = []
    for piece in FENCE.split(body or ""):
        out += [piece] if piece.startswith("```") else [p for p in re.split(r"\n\s*\n", piece) if p.strip()]
    return [b.strip() for b in out if b.strip()]


def key(block: str, title: str, topic: str) -> str:
    text = block.lower()
    for name in (title.split(": ", 1)[-1], title, topic):
        text = text.replace(name.lower(), "~")
    return " ".join(text.split())


def as_markdown(section: dict) -> str:
    """The body plus the diagrams, examples and failures that fully written lessons export as separate keys."""
    body = section.get("body", "")
    if section.get("diagrams") and "concept" in section["heading"].lower():
        body = "### How it works\n\n" + body  # that part of a written lesson has no sub-heading of its own
    for d in section.get("diagrams", []):
        items = d.get("steps") or d.get("layers") or d.get("nodes") or []
        drawn = "\n".join(f"{i['name']}: {i['detail']}" for i in items)
        body += f"\n\n### Diagram: {d['title']}\n\n```text\n{drawn}\n```"
    for e in section.get("examples", []):
        body += f"\n\n### Example: {e['title']}\n\n```{e.get('lang') or 'text'}\n{e.get('code', '')}\n```"
    if section.get("failures"):
        rows = "\n".join(f"| {f['symptom']} | {f['cause']} | {f['fix']} |" for f in section["failures"])
        body += f"\n\n### Troubleshooting\n\n| Symptom | Cause | Fix |\n|---|---|---|\n{rows}"
    return body


def load(data: Path) -> list[dict]:
    rows = []
    for course in json.loads((data / "tutorials" / "index.json").read_text(encoding="utf-8")):
        if course["topic"] not in TOPICS:
            continue
        bodies = json.loads((data / "tutorials" / f"{course['slug']}.json").read_text(encoding="utf-8"))
        for t in course["tutorials"]:
            rows.append({"course": course["slug"], "topic": course["topic"], "slug": t["slug"], "title": t["title"],
                         "level": t.get("track") or t["level"],
                         "sections": [{**s, "body": as_markdown(s)} for s in bodies.get(t["slug"], [])]})
    return rows


def measure(rows: list[dict]) -> list[dict]:
    seen = collections.Counter()
    for r in rows:
        seen.update({key(b, r["title"], r["topic"]) for s in r["sections"] for b in blocks(s["body"])})
    for r in rows:
        own: list[tuple[str, str]] = []  # (heading, block) that is not template text
        for i, s in enumerate(r["sections"]):
            heading = s["heading"].lower() + (" first" if i == 0 else "")
            # Sub-headings inside a section say what the following blocks are about, even shared ones.
            sub = ""
            for b in blocks(s["body"]):
                if b.startswith("#"):
                    sub = b.split("\n")[0].lstrip("# ").lower()
                if seen[key(b, r["title"], r["topic"])] < REPEATED:
                    own.append((f"{heading} {sub}", b))
            if s.get("code", "").strip():
                own.append((heading, f"```{s.get('lang') or 'bash'}\n{s['code']}\n```"))

        def words(*hints) -> int:
            return sum(len(b.split()) for h, b in own if any(x in h for x in hints) and not b.startswith(("```", "#")))

        text = "\n".join(b for _, b in own)
        r["words"] = len(FENCE.sub(" ", text).split())
        r["has"] = {
            "concept": words("overview", "first", "concept", "how it works", "what it is", "why") >= 60,
            "arch": words("architecture", "how it works", "components", "anatomy") >= 30
            or any("|" in b and "architecture" in h for h, b in own),
            "diagram": "```mermaid" in text or any(b.startswith("```text") and "diagram" in h or
                                                   b.startswith("```text") and "drawn" in h for h, b in own),
            "example": any(x in h for h, _ in own for x in ("worked example", "walkthrough", "hands-on", "example")),
            "output": any(re.search(r"(?m)^\$ .+\n(?!\$ |```).+", b) for _, b in own if b.startswith("```")),
            "failures": words("pitfall", "troubleshoot", "failure", "symptom") >= 30
            or any("symptom" in b.lower() and "|" in b for _, b in own),
            "real": words("real work", "in production", "real-world", "production", "incident", "operat") >= 8,
            "quiz": any(len(s.get("quiz", {}).get("questions", [])) >= 3 for s in r["sections"]),
        }
        r["score"] = sum(r["has"].values())
    return rows


def thin(r: dict) -> bool:
    return r["score"] < 6 or r["words"] < 350


def report(rows: list[dict], before: list[dict] | None) -> str:
    old = {r["slug"]: r for r in before or []}
    lines = ["# Infrastructure tutorial gaps", "",
             "Written by `tools/measure_tutorial_gaps.py` from the generated website data. Template text "
             f"(the same block in {REPEATED} or more tutorials) is ignored. A tutorial is **thin** when it has fewer "
             "than 6 of the 8 kinds of material, or under 350 words of its own. The checks show presence, not quality.",
             ""]
    lines += [f"Tutorials in scope: {len(rows)}. Thin: {sum(map(thin, rows))}."]
    if before:
        better = [r for r in rows if r["slug"] in old and (r["score"] > old[r["slug"]]["score"]
                                                           or r["words"] > old[r["slug"]]["words"] + 100)]
        lines += [f"Before this change: {len(before)} tutorials, {sum(map(thin, before))} thin. "
                  f"Existing tutorials improved: {len(better)}. New tutorials: {sum(r['slug'] not in old for r in rows)}."]
    lines += ["", "## By technology", "",
              "| Technology | Tutorials | Thin | Levels covered | " + " | ".join(n for _, n in CHECKS) + " |",
              "|" + "---|" * (4 + len(CHECKS))]
    for topic in TOPICS:
        mine = [r for r in rows if r["topic"] == topic]
        if not mine:
            continue
        levels = ", ".join(x for x in LEVELS if any(r["level"] == x for r in mine))
        lines.append(f"| {topic} | {len(mine)} | {sum(map(thin, mine))} | {levels} | "
                     + " | ".join(f"{sum(r['has'][k] for r in mine)}/{len(mine)}" for k, _ in CHECKS) + " |")
    lines += ["", "## By tutorial", "", "`y` present, `-` missing. Own words excludes template text and code.", "",
              "| Course | Tutorial | Level | Own words" + (" (before)" if before else "") + " | "
              + " | ".join(n for _, n in CHECKS) + " | State |", "|" + "---|" * (5 + len(CHECKS))]
    for r in sorted(rows, key=lambda r: (TOPICS.index(r["topic"]), r["course"])):
        was = old.get(r["slug"])
        count = f"{r['words']}" + (f" ({was['words'] if was else 'new'})" if before else "")
        lines.append(f"| {r['course']} | `{r['slug']}` | {r['level']} | {count} | "
                     + " | ".join("y" if r["has"][k] else "-" for k, _ in CHECKS)
                     + f" | {'thin' if thin(r) else 'ok'} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=ROOT / "site" / "data")
    ap.add_argument("--baseline", type=Path)
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "TUTORIAL-GAPS-infra.md")
    args = ap.parse_args()
    rows = measure(load(args.data))
    before = measure(load(args.baseline)) if args.baseline else None
    args.out.write_text(report(rows, before), encoding="utf-8")
    print(f"{len(rows)} tutorials, {sum(map(thin, rows))} thin -> {args.out}")


if __name__ == "__main__":
    main()
