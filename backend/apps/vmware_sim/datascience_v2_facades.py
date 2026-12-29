"""Data Science V2 facades — notebooks, SQL queries, cleaning pipeline.

Learner language: Lab Environment / Lab Server — never Simulation/Sandbox/Mock.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def seed_v2() -> dict[str, Any]:
    return {
        "notebooks": [
            {
                "id": "nb-main",
                "title": "Lab notebook",
                "cells": [
                    {"id": "c1", "type": "markdown", "source": "# Lab Environment notebook\nExplore the dataset, then build the dashboard."},
                    {"id": "c2", "type": "code", "source": "df.head()", "output": None},
                ],
            }
        ],
        "sql_history": [],
        "cleaning_steps": [],
    }


def ensure_v2(state: dict) -> None:
    for key, value in seed_v2().items():
        if key not in state or state.get(key) is None:
            state[key] = value if not isinstance(value, list) else list(value)


def _preview_rows(state: dict, limit: int = 5) -> list[dict]:
    ds = state.get("dataset") or {}
    rows = ds.get("rows") or []
    return rows[:limit]


def _row_matches_where(row: dict, col: str, op: str, lit: str, num_lit: float | None) -> bool:
    val = row.get(col)
    if num_lit is not None:
        try:
            v = float(val)
        except (TypeError, ValueError):
            return False
        if op == "=":
            return v == num_lit
        if op in ("!=", "<>"):
            return v != num_lit
        if op == ">":
            return v > num_lit
        if op == "<":
            return v < num_lit
        if op == ">=":
            return v >= num_lit
        if op == "<=":
            return v <= num_lit
        return False
    sval = "" if val is None else str(val)
    if op == "=":
        return sval == str(lit)
    if op in ("!=", "<>"):
        return sval != str(lit)
    return False


def _parse_where(sql: str) -> tuple[str, str, str, float | None] | None:
    import re

    wh = re.search(
        r"\bWHERE\s+(\w+)\s*(=|!=|<>|>=|<=|>|<)\s*(?:'([^']*)'|\"([^\"]*)\"|(-?\d+(?:\.\d+)?))",
        sql,
        re.I,
    )
    if not wh:
        return None
    col, op = wh.group(1), wh.group(2)
    lit = wh.group(3) if wh.group(3) is not None else (
        wh.group(4) if wh.group(4) is not None else wh.group(5)
    )
    num_lit = None
    try:
        num_lit = float(lit)
    except (TypeError, ValueError):
        pass
    return col, op, lit, num_lit


def _apply_join(sql: str, cols: list, rows: list, tables: dict | None) -> tuple[list, list] | None:
    """INNER JOIN primary rows with dataset.tables[name] (or self-join).

    Supports: FROM t [a] JOIN other [b] ON a.col = b.col
    Output columns are prefixed with left_/right_ aliases when both sides share names.
    """
    import re

    tables = tables or {}
    jm = re.search(
        r"\bJOIN\s+(\w+)(?:\s+(?:AS\s+)?(\w+))?\s+ON\s+"
        r"(?:(\w+)\.)?(\w+)\s*=\s*(?:(\w+)\.)?(\w+)",
        sql,
        re.I,
    )
    if not jm:
        return None
    right_name = jm.group(1)
    right_alias = (jm.group(2) or right_name).lower()
    left_col, right_col = jm.group(4), jm.group(6)

    if right_name in tables:
        r_meta = tables[right_name] or {}
        right_rows = list(r_meta.get("rows") or [])
        right_cols = list(r_meta.get("columns") or (right_rows[0].keys() if right_rows else []))
    else:
        # Self-join against the primary dataset
        right_rows = list(rows)
        right_cols = list(cols)

    joined: list[dict] = []
    for left in rows:
        lv = left.get(left_col)
        for right in right_rows:
            if right.get(right_col) != lv:
                continue
            out: dict = {}
            for c in cols:
                out[f"left_{c}" if c in right_cols else c] = left.get(c)
            for c in right_cols:
                out[f"{right_alias}_{c}" if c in cols else c] = right.get(c)
            joined.append(out)
    if joined:
        out_cols = list(joined[0].keys())
    else:
        out_cols = [
            *(f"left_{c}" if c in right_cols else c for c in cols),
            *(f"{right_alias}_{c}" if c in cols else c for c in right_cols),
        ]
    return joined, out_cols


def _apply_group_by(sql: str, work: list, cols: list) -> tuple[list, list] | None:
    """GROUP BY col with COUNT(*) / SUM(col) / AVG(col)."""
    import re

    gb = re.search(r"\bGROUP\s+BY\s+(\w+)", sql, re.I)
    if not gb:
        return None
    gcol = gb.group(1)
    buckets: dict[Any, list] = {}
    for r in work:
        buckets.setdefault(r.get(gcol), []).append(r)

    sel = re.search(r"\bSELECT\s+(.+?)\s+FROM\b", sql, re.I | re.S)
    if not sel:
        sel = re.search(r"\bSELECT\s+(.+?)(?:\s+GROUP\s+BY|\s+ORDER\s+BY|\s+LIMIT|$)", sql, re.I | re.S)
    raw = (sel.group(1) if sel else "*").strip()
    parts = [p.strip() for p in raw.split(",")]

    result = []
    for key, group in buckets.items():
        row: dict = {gcol: key}
        for part in parts:
            low = part.lower()
            if low in ("*", gcol.lower()) or part.strip("`'\"") == gcol:
                row[gcol] = key
                continue
            cm = re.match(r"count\s*\(\s*\*\s*\)(?:\s+as\s+(\w+))?", low)
            if cm:
                row[cm.group(1) or "count"] = len(group)
                continue
            sm = re.match(r"(sum|avg|min|max)\s*\(\s*(\w+)\s*\)(?:\s+as\s+(\w+))?", low)
            if sm:
                fn, col, alias = sm.group(1), sm.group(2), sm.group(3)
                nums = []
                for g in group:
                    try:
                        nums.append(float(g.get(col)))
                    except (TypeError, ValueError):
                        pass
                label = alias or f"{fn}_{col}"
                if not nums:
                    row[label] = None
                elif fn == "sum":
                    row[label] = sum(nums)
                elif fn == "avg":
                    row[label] = sum(nums) / len(nums)
                elif fn == "min":
                    row[label] = min(nums)
                elif fn == "max":
                    row[label] = max(nums)
                continue
            # bare column — take first in group
            col = part.strip("`'\"").split()[0]
            if col.lower() != gcol.lower() and col in (cols or []):
                row[col] = group[0].get(col)
        if len(row) == 1 and gcol in row:
            row["count"] = len(group)
        result.append(row)
    out_cols = list(result[0].keys()) if result else [gcol, "count"]
    return result, out_cols


def _safe_ident(name: str, fallback: str = "col") -> str:
    import re

    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", str(name or fallback))
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"c_{cleaned}"
    return cleaned[:64]


def _run_sql_sqlite(
    sql: str, cols: list, rows: list, tables: dict | None = None,
) -> tuple[list, str]:
    """Execute learner SQL via stdlib sqlite3 over the in-memory dataset.

    Primary table is registered as ``t`` (and ``dataset``). Extra tables from
    ``dataset.tables`` are created by name. Falls through to the façade parser
    on sqlite errors so labs keep working for the supported mini-dialect.
    """
    import sqlite3

    from common import sql_guard

    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row

    def _load(name: str, columns: list, data: list) -> None:
        cols_local = list(columns) or (
            list(data[0].keys()) if data and isinstance(data[0], dict) else []
        )
        if not cols_local:
            con.execute(f'CREATE TABLE "{_safe_ident(name)}" (id INTEGER)')
            return
        idents = [_safe_ident(c, f"c{i}") for i, c in enumerate(cols_local)]
        # Keep original→ident map for inserts
        colmap = list(zip(cols_local, idents))
        ddl = ", ".join(f'"{i}" TEXT' for i in idents)
        tname = _safe_ident(name)
        con.execute(f'CREATE TABLE "{tname}" ({ddl})')
        placeholders = ", ".join("?" for _ in idents)
        insert = f'INSERT INTO "{tname}" VALUES ({placeholders})'
        for row in data:
            con.execute(insert, [None if row.get(c) is None else str(row.get(c)) for c, _ in colmap])

    _load("t", cols, rows)
    _load("dataset", cols, rows)
    for tname, meta in (tables or {}).items():
        meta = meta or {}
        _load(str(tname), meta.get("columns") or [], meta.get("rows") or [])

    sql_guard.confine(con)  # learner SQL: nothing outside this in-memory database, limited time and memory
    with sql_guard.time_limit(con, 3.0):
        cur = con.execute(sql)
        fetched = cur.fetchmany(50)
    if not fetched:
        # DDL / empty SELECT
        if cur.description is None:
            return [], "ok (no rows)"
        return [], "0 row(s) returned"
    keys = [d[0] for d in cur.description]
    result = [dict(zip(keys, row)) for row in fetched]
    # Prefer native types where values look numeric
    for row in result:
        for k, v in list(row.items()):
            if isinstance(v, str):
                try:
                    if "." in v:
                        row[k] = float(v)
                    else:
                        row[k] = int(v)
                except ValueError:
                    pass
    return result, f"{len(result)} row(s) returned"


def _parse_sql(sql: str, cols: list, rows: list, tables: dict | None = None) -> tuple[list, str]:
    """Minimal SQL-over-dataset evaluator (SELECT / WHERE / JOIN / GROUP BY / ORDER / LIMIT).

    Not a full SQL engine — enough that different queries yield different outputs
    so the SQL editor is gradeable teaching surface rather than a COUNT stub.
    """
    import re

    upper = sql.upper()
    work = list(rows)
    project = list(cols)

    joined = _apply_join(sql, cols, rows, tables)
    if joined is not None:
        work, project = joined

    wh = _parse_where(sql)
    if wh:
        col, op, lit, num_lit = wh
        work = [r for r in work if _row_matches_where(r, col, op, lit, num_lit)]

    grouped = _apply_group_by(sql, work, project)
    if grouped is not None:
        work, project = grouped
    elif re.search(r"\bCOUNT\s*\(", upper) or re.search(r"\bCOUNT\s+\*", upper):
        return [{"count": len(work)}], f"count = {len(work)}"
    else:
        sel = re.search(r"\bSELECT\s+(.+?)\s+FROM\b", sql, re.I | re.S)
        if not sel:
            sel = re.search(r"\bSELECT\s+(.+)$", sql, re.I | re.S)
        if sel:
            raw = sel.group(1).strip()
            if "*" not in raw and "COUNT" not in raw.upper():
                wanted = [c.strip().strip("`'\"") for c in raw.split(",")]
                project = [c for c in wanted if c in project] or list(project)

    ob = re.search(r"\bORDER\s+BY\s+(\w+)(?:\s+(ASC|DESC))?", sql, re.I)
    if ob:
        col, direction = ob.group(1), (ob.group(2) or "ASC").upper()
        reverse = direction == "DESC"

        def _key(row: dict):
            v = row.get(col)
            return (v is None, v)

        try:
            work = sorted(work, key=_key, reverse=reverse)
        except TypeError:
            work = sorted(work, key=lambda r: str(r.get(col) or ""), reverse=reverse)

    lim = re.search(r"\bLIMIT\s+(\d+)", sql, re.I)
    if lim:
        work = work[: int(lim.group(1))]
    else:
        work = work[:50]

    result = [{c: r.get(c) for c in project} for r in work]
    return result, f"{len(result)} row(s) returned"


def execute_dataset_sql(
    sql: str, cols: list, rows: list, tables: dict | None = None,
) -> tuple[list, str]:
    """Prefer real sqlite3; fall back to the mini façade parser."""
    try:
        return _run_sql_sqlite(sql, cols, rows, tables=tables)
    except Exception:  # noqa: BLE001 — façade covers teaching dialect
        return _parse_sql(sql, cols, rows, tables=tables)


def _looks_like_pandas(src: str) -> bool:
    low = (src or "").lower()
    return (
        "import pandas" in low
        or "from pandas" in low
        or "pd." in (src or "")
        or "dataframe" in low
    )


# Runtime lockdown (hardening pass 2), applied in the child right before learner code
# runs. It is a second layer behind the AST gate: an audit hook (cannot be removed
# from Python code) that refuses sockets and DNS, process creation, ctypes, writes
# outside the temp working directory and reads outside the interpreter's own tree.
# In-process only (no namespaces); the dedicated sandbox container remains the
# strong boundary where SANDBOX_DOCKER is enabled.
_NOTEBOOK_LOCKDOWN = r'''
import os, sys
def _lockdown():
    import socket, sysconfig  # noqa: F401  (preload so later imports stay cheap)
    def _real(p):
        return os.path.realpath(p)
    roots = {sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix}
    roots.update(p for p in sys.path if p and os.path.isabs(p))
    roots.update(v for v in sysconfig.get_paths().values() if v)
    read_roots = tuple(sorted({_real(r) for r in roots if r}))
    cwd = _real(os.getcwd())
    dev_ok = {"/dev/null", "/dev/zero", "/dev/urandom", "/dev/random"}
    deny_exact = {
        "socket.__new__", "socket.connect", "socket.bind", "socket.getaddrinfo",
        "socket.gethostbyname", "socket.gethostbyname_ex", "socket.gethostbyaddr",
        "socket.getnameinfo", "socket.getservbyname", "socket.getservbyport",
        "socket.sendmsg", "socket.sendto", "socket.socketpair",
        "subprocess.Popen", "os.system", "os.fork", "os.forkpty", "os.posix_spawn",
        "os.spawn", "os.kill", "os.killpg", "os.remove", "os.unlink", "os.rename",
        "os.replace", "os.rmdir", "os.mkdir", "os.chmod", "os.chown", "os.symlink",
        "os.link", "os.truncate", "os.chdir", "os.chroot", "os.setuid", "os.setgid",
        "shutil.rmtree", "shutil.copyfile", "shutil.move", "tempfile.mkstemp",
        "tempfile.mkdtemp", "webbrowser.open", "urllib.Request",
    }
    def _under(path, roots_):
        return any(path == r or path.startswith(r.rstrip(os.sep) + os.sep) for r in roots_)
    def _path_of(arg):
        if isinstance(arg, int):
            return None
        if isinstance(arg, bytes):
            arg = os.fsdecode(arg)
        if not isinstance(arg, str):
            return None
        return _real(arg if os.path.isabs(arg) else os.path.join(cwd, arg))
    def _hook(event, args):
        if event in deny_exact or event.startswith(("os.exec", "ctypes.", "os.posix_spawn")):
            raise PermissionError("blocked by notebook sandbox: " + event)
        if event == "open":
            path = _path_of(args[0])
            if path is None:
                return
            mode = args[1] if len(args) > 1 and isinstance(args[1], str) else ""
            flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
            write = any(c in mode for c in "wax+") or bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC))
            if write:
                if not _under(path, (cwd,)):
                    raise PermissionError("blocked by notebook sandbox: write outside working directory")
            elif not (_under(path, read_roots) or _under(path, (cwd,)) or path in dev_ok):
                raise PermissionError("blocked by notebook sandbox: read outside allowed paths")
        elif event in ("os.listdir", "os.scandir"):
            path = _path_of(args[0]) if args else cwd
            if path is not None and not (_under(path, read_roots) or _under(path, (cwd,))):
                raise PermissionError("blocked by notebook sandbox: directory listing")
    sys.addaudithook(_hook)
'''

# Child-process harness for notebook cells.  SECURITY: learner code must never run
# inside the web process.  The parent runs this under ``code_exec._run_program``
# (scrubbed env, temp cwd, wall-clock timeout, RLIMIT_*), and the child additionally
# applies an AST gate (no imports, no dunder/private attribute access, no
# exec/eval/open/getattr...) and a whitelist ``__builtins__``.
_NOTEBOOK_CHILD = r'''
import ast, json, sys
_req = json.loads(sys.stdin.read())
_BAD_NAMES = {"exec", "eval", "compile", "open", "input", "getattr", "setattr", "delattr",
              "globals", "locals", "vars", "dir", "breakpoint", "help", "memoryview",
              "exit", "quit", "type", "super", "object", "classmethod", "staticmethod",
              "property", "__import__", "__builtins__", "__loader__", "__spec__"}
_ALLOWED = ("abs all any bool dict enumerate filter float int isinstance len list map max min "
            "range reversed round set sorted str sum tuple zip print repr True False None "
            "Exception ValueError TypeError KeyError IndexError ZeroDivisionError").split()
def _gate(src):
    tree = ast.parse(src)
    for n in ast.walk(tree):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            raise ValueError("imports are not allowed in notebook cells")
        if isinstance(n, (ast.While, ast.AsyncFunctionDef, ast.Await, ast.Global, ast.Nonlocal,
                          ast.ClassDef)):
            raise ValueError("%s is not allowed in notebook cells" % type(n).__name__)
        if isinstance(n, ast.Attribute) and n.attr.startswith("_"):
            raise ValueError("private attribute access is not allowed")
        if isinstance(n, ast.Name) and (n.id in _BAD_NAMES or n.id.startswith("__")):
            raise ValueError("name %r is not allowed" % n.id)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and "__" in n.value:
            raise ValueError("dunder strings are not allowed")
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Pow, ast.Mult, ast.LShift)):
            for c in ast.walk(n):
                if isinstance(c, ast.Constant) and isinstance(c.value, int) and c.value > 10**7:
                    raise ValueError("number too large")
_gate(_req["src"])
g = {"__name__": "__notebook__"}
exec(_req["shim"], g)
import builtins as _b
_safe = {k: getattr(_b, k) for k in _ALLOWED}
g["__builtins__"] = _safe
pd = g["pd"]
df = pd.DataFrame({c: [r.get(c) for r in _req["rows"]] for c in _req["cols"]})
g["df"] = df
_lockdown()  # from here on: no network, no process creation, confined file access
lines = _req["src"].splitlines()
result_obj = None
body, last = "\n".join(lines[:-1]), lines[-1]
if body.strip():
    exec(compile(body, "<notebook>", "exec"), g)
try:
    result_obj = eval(compile(last, "<notebook>", "eval"), g)
except SyntaxError:
    exec(compile(last, "<notebook>", "exec"), g)
    result_obj = g.get("df")
if hasattr(result_obj, "to_dicts"):
    out = {"type": "table", "rows": result_obj.to_dicts()[:20]}
elif hasattr(result_obj, "shape") and not isinstance(result_obj, (str, bytes)):
    out = {"type": "text", "text": str(result_obj.shape)}
elif isinstance(result_obj, str):
    out = {"type": "text", "text": result_obj}
elif result_obj is None:
    out = {"type": "text", "text": "ok " + str(getattr(g.get("df"), "shape", ""))}
else:
    out = {"type": "text", "text": str(result_obj)[:500]}
sys.stdout.write("\n@@RESULT@@" + json.dumps(out, default=str))
'''

_NOTEBOOK_MAX_SOURCE = 4000
_NOTEBOOK_TIMEOUT_S = 5


def _run_pandas_notebook_cell(src: str, cols: list, rows: list) -> dict:
    """Execute a notebook cell against a pandas shim seeded with the dataset.

    Runs in a sandboxed child process (never in the web process); raises on any
    refusal/failure so the caller renders ``pandas error: ...``.
    """
    import json
    import re
    import sys
    import tempfile

    from apps.labs.code_exec import _run_program
    from apps.labs.pandas_shim import PANDAS_SHIM_SOURCE

    cleaned_lines = []
    for ln in (src or "").splitlines():
        if re.match(r"^\s*import\s+pandas\b", ln):
            continue
        if re.match(r"^\s*from\s+pandas\b", ln):
            continue
        cleaned_lines.append(ln)
    cleaned = "\n".join(cleaned_lines).strip() or "df.head()"
    if len(cleaned) > _NOTEBOOK_MAX_SOURCE:
        raise ValueError("notebook cell too large")
    payload = json.dumps({
        "src": cleaned, "cols": list(cols), "rows": list(rows[:5000]),
        "shim": PANDAS_SHIM_SOURCE,
    }, default=str)
    with tempfile.TemporaryDirectory(prefix="fxl-nb-") as tmp:
        rc, out, err, timed_out = _run_program(
            [sys.executable, "-I", "-B", "-c", _NOTEBOOK_LOCKDOWN + _NOTEBOOK_CHILD], tmp,
            _NOTEBOOK_TIMEOUT_S, stdin_data=payload,
        )
    if timed_out:
        raise TimeoutError("notebook cell timed out")
    marker = "\n@@RESULT@@"
    if rc != 0 or marker not in out:
        last = (err or "").strip().splitlines()[-1:] or ["execution failed"]
        raise RuntimeError(last[0][:200])
    return json.loads(out.rsplit(marker, 1)[1])


def apply_v2_action(state: dict, action: str, payload: dict | None = None) -> dict | None:
    payload = payload or {}
    ensure_v2(state)

    if action == "run_sql":
        sql = (payload.get("sql") or payload.get("query") or "").strip()
        if not sql:
            return {"ok": False, "error": "SQL query required"}
        ds = state.get("dataset") or {}
        cols = ds.get("columns") or []
        rows = ds.get("rows") or []
        tables = ds.get("tables") or {}
        try:
            result_rows, message = execute_dataset_sql(sql, cols, rows, tables=tables)
        except Exception as exc:  # noqa: BLE001 — surface as query error
            return {"ok": False, "error": f"SQL error: {exc}"}
        entry = {
            "id": f"sql-{len(state.get('sql_history') or []) + 1}",
            "sql": sql,
            "at": _now(),
            "rows": len(result_rows),
            "preview": result_rows[:5],
        }
        state.setdefault("sql_history", []).append(entry)
        state["sql_history"] = state["sql_history"][-30:]
        return {"ok": True, "message": message, "result": entry, "preview": result_rows[:10]}

    if action == "add_clean_step":
        op = (payload.get("op") or payload.get("operation") or "drop_nulls").strip()
        column = payload.get("column") or ""
        if op not in ("drop_nulls", "fill_nulls", "rename_column"):
            return {"ok": False, "error": f"Unknown cleaning step '{op}'. Use drop_nulls, fill_nulls or rename_column."}
        if column and column not in ((state.get("dataset") or {}).get("columns") or []):
            return {"ok": False, "error": f"Unknown column '{column}'"}
        if op == "rename_column" and not (column and payload.get("to")):
            return {"ok": False, "error": "rename_column needs a column and a new name"}
        step = {
            "id": f"cl-{len(state.get('cleaning_steps') or []) + 1}",
            "op": op,
            "column": column,
            "at": _now(),
            "status": "applied",
        }
        state.setdefault("cleaning_steps", []).append(step)
        # Soft-mutate preview: drop nulls in column if present
        ds = state.get("dataset") or {}
        rows = ds.get("rows") or []
        if op == "drop_nulls" and column:
            before = len(rows)
            ds["rows"] = [r for r in rows if r.get(column) not in (None, "", "null")]
            step["rows_removed"] = before - len(ds["rows"])
        elif op == "fill_nulls" and column:
            fill = payload.get("value") or "0"
            for r in rows:
                if r.get(column) in (None, "", "null"):
                    r[column] = fill
            step["filled"] = True
        elif op == "rename_column" and column and payload.get("to"):
            new = payload["to"]
            cols = ds.get("columns") or []
            if column in cols:
                ds["columns"] = [new if c == column else c for c in cols]
                for r in rows:
                    if column in r:
                        r[new] = r.pop(column)
            step["to"] = new
        return {"ok": True, "message": f"Cleaning step '{op}' applied", "step": step}

    if action == "add_notebook_cell":
        nb_id = payload.get("notebook_id") or "nb-main"
        nb = next((n for n in state.get("notebooks") or [] if n.get("id") == nb_id), None)
        if not nb:
            return {"ok": False, "error": "Notebook not found"}
        cell = {
            "id": f"c{len(nb.get('cells') or []) + 1}",
            "type": payload.get("type") or "code",
            "source": payload.get("source") or "# new cell",
            "output": None,
        }
        nb.setdefault("cells", []).append(cell)
        return {"ok": True, "message": "Cell added", "cell": cell}

    if action == "run_notebook_cell":
        nb_id = payload.get("notebook_id") or "nb-main"
        cell_id = payload.get("cell_id") or ""
        nb = next((n for n in state.get("notebooks") or [] if n.get("id") == nb_id), None)
        if not nb:
            return {"ok": False, "error": "Notebook not found"}
        cell = next((c for c in nb.get("cells") or [] if c.get("id") == cell_id), None)
        if not cell:
            return {"ok": False, "error": "Cell not found"}
        src = (cell.get("source") or "").strip()
        preview = _preview_rows(state, 5)
        ds = state.get("dataset") or {}
        rows = ds.get("rows") or []
        cols = ds.get("columns") or []
        low = src.lower()
        if _looks_like_pandas(src) and cell.get("type") != "markdown":
            try:
                cell["output"] = _run_pandas_notebook_cell(src, cols, rows)
            except Exception as exc:  # noqa: BLE001
                cell["output"] = {"type": "text", "text": f"pandas error: {exc}"}
        elif "head" in low or "preview" in low:
            cell["output"] = {"type": "table", "rows": preview}
        elif "tail" in low:
            cell["output"] = {"type": "table", "rows": rows[-5:]}
        elif "shape" in low or ("len(" in low and "df" in low):
            cell["output"] = {
                "type": "text",
                "text": f"({len(rows)}, {len(cols)})",
            }
        elif "columns" in low or "dtypes" in low:
            cell["output"] = {"type": "text", "text": ", ".join(str(c) for c in cols)}
        elif "describe" in low or "mean(" in low or "median(" in low:
            stats = []
            for c in cols:
                nums = []
                for r in rows:
                    try:
                        nums.append(float(r.get(c)))
                    except (TypeError, ValueError):
                        pass
                if nums:
                    avg = sum(nums) / len(nums)
                    stats.append(f"{c}: mean={avg:.3g} n={len(nums)}")
            cell["output"] = {
                "type": "text",
                "text": "\n".join(stats) if stats else "No numeric columns",
            }
        elif "value_counts" in low:
            # value_counts on first categorical-ish column mentioned, else first col
            target = cols[0] if cols else None
            for c in cols:
                if c in src:
                    target = c
                    break
            counts: dict[str, int] = {}
            if target:
                for r in rows:
                    k = str(r.get(target))
                    counts[k] = counts.get(k, 0) + 1
            cell["output"] = {
                "type": "table",
                "rows": [{"value": k, "count": v} for k, v in list(counts.items())[:20]],
            }
        elif "iloc" in low or "loc[" in low:
            cell["output"] = {"type": "table", "rows": preview[:1]}
        elif cell.get("type") == "markdown":
            cell["output"] = None
        else:
            cell["output"] = {
                "type": "text",
                "text": f"Executed in Lab Environment · {len(preview)} sample rows",
            }
        cell["ran_at"] = _now()
        return {"ok": True, "message": "Cell executed", "cell": cell}

    return None


def v2_public(state: dict) -> dict:
    ensure_v2(state)
    return {
        "notebooks": state.get("notebooks") or [],
        "sql_history": (state.get("sql_history") or [])[-10:],
        "cleaning_steps": state.get("cleaning_steps") or [],
    }
