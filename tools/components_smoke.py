"""Downloads every optional component for real and uses it (needs the internet; run in CI, not with the unit tests).

    cd backend && DJANGO_SETTINGS_MODULE=config.settings_desktop python ../tools/components_smoke.py
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "backend"))
os.environ.setdefault("FIXITLAB_DATA_DIR", tempfile.mkdtemp(prefix="fxl-smoke-"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings_desktop")

import django  # noqa: E402

django.setup()

from apps.labs import optional_runtimes, playground_engine as pg  # noqa: E402
from desktop import components, jobs, pg_server  # noqa: E402

failed = []


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'} {name} {'' if ok else detail}", flush=True)
    if not ok:
        failed.append(name)


for component_id in components.COMPONENTS:
    job = jobs.Job(id=component_id, kind=component_id)
    try:
        components.install(job, component_id)
        check(f"install {component_id} ({components.size_on_disk(component_id) // 1_000_000} MB)", True)
    except Exception as exc:  # noqa: BLE001
        check(f"install {component_id}", False, repr(exc))

for slug in ("go", "typescript"):
    definition = pg.get_definition(slug)
    result = pg.run_code(definition, definition["starter_code"])
    check(f"{slug} runs", result["ok"] and ("square 3 9" in result["stdout"] or "web-01: 4" in result["stdout"]), result)
result = pg.run_code(pg.get_definition("go"), 'package main\nimport ("fmt"; "net/http")\nfunc main() { _, err := http.Get("http://example.com"); fmt.Println("offline", err != nil) }')
check("go has no network", "offline true" in result.get("stdout", ""), result)
result = pg.run_code(pg.get_definition("typescript"), 'const n: number = "four"')
check("typescript reports type errors", "TS2322" in result.get("stderr", ""), result)
errors, _ = optional_runtimes.check_typescript('/// <reference path="/etc/hosts" />\nconsole.log(1)')
check("typescript reads no other file", "127.0.0.1" not in errors, errors)

definition = pg.get_definition("postgres")
for sql, wanted in (("SELECT version()", "PostgreSQL 17"),
                    ("CREATE TABLE t(a int); INSERT INTO t VALUES (7); SELECT a FROM t", "7"),
                    ("SELECT count(*) FROM (SELECT * FROM generate_series(1, 100)) g", "100")):
    result = pg.run_sql("smoke", definition, sql)
    check(f"postgres {sql[:30]}", result["ok"] and wanted in str(result["rows"]), result)
for sql in ("COPY t TO PROGRAM 'id'", "SELECT pg_read_file('/etc/hosts')", "SELECT pg_sleep(30)"):
    result = pg.run_sql("smoke", definition, sql)
    check(f"postgres refuses {sql[:30]}", not result["ok"], result)
big = pg.run_sql("smoke", definition, "SELECT generate_series(1, 100000)")
check("postgres truncates large results", big["ok"] and big["truncated"] and len(big["rows"]) == pg.MAX_SQL_ROWS, big.get("error"))
pg.reset("smoke")
pg_server.stop()
check("postgres stopped", not (components.root() / "postgres/cache/data/postmaster.pid").exists())

linux = components.folder("linux")
if linux:
    done = subprocess.run(["node", str(HERE / "real_linux_smoke.js"), str(linux)], capture_output=True, text=True,
                          timeout=600)
    check("linux boots and runs a command", done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:])

for component_id in components.COMPONENTS:
    components.remove(component_id)
    check(f"remove {component_id}", components.size_on_disk(component_id) == 0)
sys.exit(1 if failed else 0)
