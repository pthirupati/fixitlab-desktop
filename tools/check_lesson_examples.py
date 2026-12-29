#!/usr/bin/env python3
"""Run every lesson example that shows output, and compare.

    python3 tools/check_lesson_examples.py --node-dir DIR [--report FILE] [--only NAME]

Reads backend/apps/tutorials/notes_code/*.md (FORMAT.md there lists the runners).
DIR holds node_modules with esbuild, typescript, react, express, jsdom and playwright.
It executes the lesson code and expects scratch PostgreSQL, Redis and MongoDB
servers that it may empty, so it is meant for CI.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOTES = ROOT / "backend" / "apps" / "tutorials" / "notes_code" / "__init__.py"
SHARED_SERVER = {"psql", "redis", "mongo"}  # one server each: run these one at a time
HTML_RUNNER = """
const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1000, height: 700 } });
  p.on('console', m => console.log(m.text()));
  p.on('pageerror', e => console.log('Uncaught ' + e.message));
  await p.goto('file://' + process.argv[2], { waitUntil: 'load' });
  await p.waitForTimeout(400);
  await b.close();
})();
"""


def load():
    spec = importlib.util.spec_from_file_location("notes_code", NOTES)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tidy(text: str) -> str:
    """Drop colour codes and trailing blanks, which a reader cannot see."""
    return "\n".join(line.rstrip() for line in re.sub(r"\x1b\[[0-9;]*m", "", text).rstrip().split("\n"))


def clean(text: str, work: str) -> str:
    """Also write the throwaway directory as ``.``."""
    return tidy(text.replace(os.path.realpath(work), ".").replace(work, "."))


def run(lang: str, code: str, node_dir: Path) -> str:
    env = {**os.environ, "NODE_NO_WARNINGS": "1", "PYTHONWARNINGS": "ignore", "TZ": "UTC",
           "LANG": "C.UTF-8", "NO_COLOR": "1", "NODE_PATH": str(node_dir / "node_modules")}
    bin_dir = node_dir / "node_modules" / ".bin"
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    # Inside node_dir so that import and require find the packages.
    with tempfile.TemporaryDirectory(prefix="ex-", dir=node_dir) as work:
        def go(cmd, stdin=None):
            try:
                r = subprocess.run(cmd, cwd=work, env=env, input=stdin, text=True, timeout=60,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            except subprocess.TimeoutExpired:
                return 124, "TIMEOUT"
            return r.returncode, r.stdout

        def write(name, text=code):
            path = Path(work) / name
            path.write_text(text + "\n", encoding="utf-8")
            return str(path)

        if lang == "python":
            write("main.py")
            out = go(["python3", "main.py"])[1]
        elif lang == "js":
            esm = re.search(r"(?m)^\s*(import\s|export\s|await\s|(const|let)\s.*=\s*await\s)", code)
            out = go(["node", write("main.mjs" if esm and "require(" not in code else "main.js")])[1]
        elif lang in ("jsx", "tsx"):
            write(f"main.{lang}")
            status, out = go(["esbuild", f"main.{lang}", "--bundle", "--platform=node", "--jsx=automatic",
                              "--log-level=error", "--outfile=out.js", "--packages=external"])
            if not status:
                out = go(["node", "out.js"])[1]
        elif lang == "ts":
            write("main.ts")
            write("package.json", '{"type":"module"}')
            status, out = go(["tsc", "--strict", "--target", "es2022", "--module", "nodenext",
                              "--types", "node", "--pretty", "false", "main.ts"])
            if not status:
                out = go(["node", "main.js"])[1]
        elif lang == "java":
            write("Main.java")
            out = go(["java", "Main.java"])[1]
        elif lang == "bash":
            out = go(["bash", write("main.sh")])[1]
        elif lang == "sql":
            out = go(["sqlite3", ":memory:"], stdin=code + "\n")[1]
        elif lang == "psql":
            go(["psql", "-qX", "-c", "DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;"])
            out = go(["psql", "-X", "-f", write("main.sql")])[1]
            out = re.sub(r"(?m)^psql:\S*?main\.sql:\d+: ", "", out)
        elif lang == "redis":
            go(["redis-cli", "FLUSHALL"])
            out = go(["redis-cli", "--no-raw"], stdin=code + "\n")[1]
        elif lang == "mongo":
            go(["mongosh", "--quiet", "--eval", "db.dropDatabase()"])
            out = go(["mongosh", "--quiet", write("main.js")])[1]
        elif lang == "html":
            write("page.html")
            runner = node_dir / "html_runner.js"
            out = go(["node", str(runner), str(Path(work) / "page.html")])[1]
        else:
            out = f"no runner for {lang!r}"
        return clean(out, work)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--node-dir", type=Path, required=True)
    ap.add_argument("--report", type=Path)
    ap.add_argument("--only", default="", help="file name prefix")
    args = ap.parse_args()
    node_dir = args.node_dir.resolve()
    (node_dir / "html_runner.js").write_text(HTML_RUNNER)
    notes = load()
    cases = []
    for path in notes.files():
        if not path.stem.startswith(args.only):
            continue
        for number, lesson in sorted(notes.parse_file(path).items()):
            cases += [(path.stem, number, x) for x in lesson["examples"] if "output" in x]

    def check(case):
        course, number, x = case
        actual = run(x["lang"], x["code"], node_dir)
        if actual == tidy(x["output"]):
            return None
        return {"course": course, "lesson": number, "title": x["title"], "lang": x["lang"],
                "expected": x["output"], "actual": actual}

    alone = [c for c in cases if c[2]["lang"] in SHARED_SERVER]
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(check, [c for c in cases if c[2]["lang"] not in SHARED_SERVER]))
    results += [check(c) for c in alone]
    bad = [r for r in results if r]
    if args.report:
        args.report.write_text(json.dumps(bad, indent=1), encoding="utf-8")
    for r in bad:
        print(f"--- {r['course']} lesson {r['lesson']}: {r['title']}\nexpected:\n{r['expected']}\nactual:\n{r['actual'][:1500]}")
    print(f"{len(cases)} examples run, {len(bad)} differ")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
