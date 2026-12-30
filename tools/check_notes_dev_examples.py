#!/usr/bin/env python3
"""Run the examples in the hand-written notes_dev lessons that can run offline.

    python3 tools/check_notes_dev_examples.py --node-dir DIR

Covers the redis-cli sessions of the Redis lessons (needs a scratch server that it may
empty), the self-contained Java classes, and the TypeScript, CSS and HTML claims of the
frontend lessons (DIR holds typescript and playwright). Meant for CI.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import tempfile
from pathlib import Path

NOTES = Path(__file__).resolve().parent.parent / "backend" / "apps" / "tutorials" / "notes_dev"
PROMPT = "127.0.0.1:6379> "
# What the Java lessons say each runnable class prints.
JAVA_OUTPUT = {"Fees": "15\nfalse true", "Totals": "{ana=50, bo=5}", "App": "ready"}

BROWSER = """
const { chromium } = require('playwright');
const fs = require('fs'), http = require('http');
const [html, css] = [process.argv[2], process.argv[3]].map(f => fs.readFileSync(f, 'utf8'));
(async () => {
  const b = await chromium.launch(), p = await b.newPage({ viewport: { width: 1100, height: 700 } });
  await p.setContent(html);
  console.log(await p.evaluate(() => document.querySelector('#email').labels[0].textContent));
  console.log(await p.evaluate(() => document.querySelector('form').checkValidity()));
  await p.setContent(`<style>body{margin:0}.cards{width:1016px}${css}</style><div class="cards"><div>a</div></div>`);
  console.log(await p.evaluate(() => getComputedStyle(document.querySelector('.cards')).gridTemplateColumns));
  // The message a current browser logs when a policy blocks an inline script.
  const s = http.createServer((q, r) => {
    r.writeHead(200, { 'content-type': 'text/html', 'content-security-policy': "script-src 'self'" });
    r.end('<script>1</script>');
  }).listen(0);
  p.on('console', m => console.log('CSP: ' + m.text()));
  await p.goto(`http://127.0.0.1:${s.address().port}/`);
  await p.waitForTimeout(500);
  s.close();
  await b.close();
})();
"""


def blocks(name: str, lang: str) -> list[str]:
    return re.findall(rf"(?ms)^```{lang}\n(.*?)^```$", (NOTES / name).read_text(encoding="utf-8"))


def sh(cmd, **kw) -> str:
    return subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          timeout=120, **kw).stdout.rstrip()


def tidy(text: str) -> str:
    text = re.sub(r"\b\d{13}-\d+\b", "<entry-id>", text)
    return "\n".join(line.rstrip() for line in text.rstrip().split("\n"))


def redis_cases():
    for number, block in enumerate(blocks("redis-caching-zero-hero.md", "bash"), 1):
        lines = block.rstrip().split("\n")
        if not lines[0].startswith(PROMPT) or any(x.startswith(("$ ", "10.0.0.")) for x in lines):
            continue
        if any(x.startswith((PROMPT + "INFO", PROMPT + "SLOWLOG", PROMPT + "CONFIG REWRITE")) for x in lines):
            continue
        commands = [x[len(PROMPT):] for x in lines if x.startswith(PROMPT)]
        shown = "\n".join(x for x in lines if not x.startswith(PROMPT))
        sh(["redis-cli", "FLUSHALL"])
        # One command at a time: a later command may name a stream id the server chose.
        shown_ids, replies = re.findall(r"\b\d{13}-\d+\b", shown), []
        real = {}
        for command in commands:
            for old, new in real.items():
                command = command.replace(old, new)
            reply = sh(["redis-cli", "--no-raw"], input=command + "\n")
            if command.startswith("XADD ") and shown_ids:
                real[shown_ids[0]] = reply.strip('"')
            replies.append(reply)
        yield f"redis block {number}", tidy(shown), tidy("\n".join(replies))


def java_cases(work: Path):
    for block in blocks("java-zero-hero.md", "java"):
        m = re.search(r"public class (\w+)", block)
        if not m or m.group(1) not in JAVA_OUTPUT:
            continue
        name = m.group(1)
        (work / f"{name}.java").write_text(block, encoding="utf-8")
        yield f"java {name}", JAVA_OUTPUT[name], sh(["java", f"{name}.java"], cwd=work)


def frontend_cases(work: Path, node_dir: Path):
    name = "frontend-web-zero-hero.md"
    session = next(b for b in blocks(name, "bash") if "cat src/total.ts" in b)
    source = session.split("$ cat src/total.ts\n")[1].split("$ npx tsc")[0]
    (work / "src").mkdir()
    (work / "src" / "total.ts").write_text(source, encoding="utf-8")
    (work / "tsconfig.json").write_text(blocks(name, "json")[0], encoding="utf-8")
    shown = session.split("$ npx tsc --pretty false\n")[1].rstrip()
    yield "tsc error", shown, sh([str(node_dir / "node_modules" / ".bin" / "tsc"), "--pretty", "false"], cwd=work)

    (work / "page.html").write_text(blocks(name, "html")[0], encoding="utf-8")
    (work / "grid.css").write_text(blocks(name, "css")[0], encoding="utf-8")
    (work / "browser.js").write_text(BROWSER, encoding="utf-8")
    env = {**os.environ, "NODE_PATH": str(node_dir / "node_modules")}
    out = sh(["node", "browser.js", "page.html", "grid.css"], cwd=work, env=env).split("\n")
    for line in out:
        if line.startswith("CSP: "):
            print(line)
    yield "label and validity", "Email\nfalse", "\n".join(out[:2])
    yield "grid columns", "328px 328px 328px", out[2] if len(out) > 2 else ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--node-dir", type=Path, required=True)
    node_dir = ap.parse_args().node_dir.resolve()
    with tempfile.TemporaryDirectory(dir=node_dir) as tmp:
        work = Path(tmp)
        cases = [*redis_cases(), *java_cases(work), *frontend_cases(work, node_dir)]
    bad = [c for c in cases if c[1] != c[2]]
    for title, expected, actual in bad:
        print(f"--- {title}\nexpected:\n{expected}\nactual:\n{actual[:1500]}")
    print(f"{len(cases)} notes_dev examples run, {len(bad)} differ")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
