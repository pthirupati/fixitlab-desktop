"""Database clients in the lab terminal: mysql, psql, sqlite3 and their admin and dump tools.

Every statement runs on SQLite through the SQL labs' MySQL / PostgreSQL layer (``apps.labs.sql_dialect``), so rows that are
inserted are there for the next query, the next dump and the next session, and an error is the server's own error. The data is
kept with the terminal's machine (``lx(state)``), so it survives a restart. A server whose systemd unit is not active refuses
connections. The connection is confined by ``common.sql_guard``: nothing reaches a file or another database.
"""
from __future__ import annotations

import re
import sqlite3

from apps.labs.sql_dialect import Engine, SqlError, split_statements
from common import sql_guard

from .lw_core import CmdOut, lx

MAX_BYTES = 256 * 1024
MAX_ROWS = 500
SQLITE_MAGIC = "SQLite format 3\n"
UNITS = {"mysql": ("mysqld", "mariadb", "mysql"), "postgresql": ("postgresql", "postgresql-15", "postgresql-16", "postgresql-13")}
# Server-wide tables (accounts, settings); everything else in the attached schemas belongs to one database.
_GLOBAL_SCHEMAS = {"mysql": ("mysql", "performance_schema"), "postgresql": ("pg_catalog",)}
_PER_DATABASE = {"mysql": ("__lab",), "postgresql": ("__lab", "information_schema")}
_PG_PER_DATABASE_CATALOG = ("pg_policy",)
_SYSTEM_DATABASES = ("information_schema", "mysql", "performance_schema", "sys")
_NAME = r"[`\"]?([A-Za-z_][\w$-]{0,62})[`\"]?"


class ClientError(Exception):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.message, self.code = message, code


# ── server state ────────────────────────────────────────────────────────────

def _store(state) -> dict:
    return lx(state).setdefault("db", {})


def _server(state, kind: str) -> dict:
    default = {"system": None, "dbs": {} if kind == "mysql" else {"postgres": {}}}
    return _store(state).setdefault(kind, default)


def server_running(state, kind: str) -> bool:
    return any(getattr(state.services.get(unit), "active", "") == "active" for unit in UNITS[kind])


def _target(shell, kind: str, host: str | None):
    """The machine a client connects to, after checking that its server is up."""
    state = shell.state
    if host and host not in ("localhost", "127.0.0.1", "::1", state.hostname):
        if host not in ("10.0.0.10", "primary"):
            if kind == "mysql":
                raise ClientError(f"ERROR 2005 (HY000): Unknown MySQL server host '{host}' (-2)")
            raise ClientError(f'psql: error: could not translate host name "{host}" to address: Name or service not known', 2)
        state = shell._server_state()
    if not server_running(state, kind):
        if kind == "mysql":
            where = f"MySQL server on '{host}:3306' (111)" if host and host != "localhost" else \
                "local MySQL server through socket '/var/lib/mysql/mysql.sock' (2)"
            raise ClientError(f"ERROR 2002 (HY000): Can't connect to {where}")
        raise ClientError('psql: error: connection to server on socket "/var/run/postgresql/.s.PGSQL.5432" failed: '
                          "No such file or directory\n\tIs the server running locally and accepting connections on that socket?", 2)
    return state


# ── one open database ───────────────────────────────────────────────────────

def _connect():
    sql_guard._cap_heap(sql_guard._SHARED_HEAP_BYTES)
    return sqlite3.connect(":memory:", isolation_level=None, factory=sql_guard.GuardedConnection)


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _tables(con, schema: str) -> list[str]:
    return [r[0] for r in con.execute(f"SELECT name FROM {schema}.sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]


def _rows_of(con, schema: str) -> dict:
    out = {}
    for table in _tables(con, schema):
        out[f"{schema}.{table}"] = [list(r) for r in con.execute(f"SELECT * FROM {schema}.{_quote(table)}")]
    return out


def _restore_rows(con, saved: dict) -> None:
    for name, rows in (saved or {}).items():
        schema, _, table = name.partition(".")
        con.execute(f"DELETE FROM {schema}.{_quote(table)}")
        if rows:
            con.executemany(f"INSERT INTO {schema}.{_quote(table)} VALUES ({','.join('?' * len(rows[0]))})", rows)


class Database:
    def __init__(self, kind: str, server: dict | None, name: str):
        self.kind, self.server, self.name = kind, server, name
        saved = (server["dbs"].get(name) if server is not None else None) or {}
        self.con = _connect()
        self.engine = Engine(self.con, kind)
        if saved.get("dump"):
            self.con.executescript(saved["dump"])
        if server is not None:
            _restore_rows(self.con, server.get("system"))
            _restore_rows(self.con, saved.get("meta"))
        self.engine.lock()

    def execute(self, stmt) -> dict:
        try:
            with sql_guard.time_limit(self.con, 5):
                return self.engine.execute(stmt)
        except SqlError as exc:
            raise ClientError(exc.message)
        except sqlite3.Error as exc:
            raise ClientError(f"Error: {exc}")

    def dump(self) -> str:
        return "\n".join(self.con.iterdump())

    def save(self) -> None:
        if self.server is None:
            return
        if self.con.in_transaction:
            self.con.execute("ROLLBACK")
        dump = self.dump()
        if len(dump) > MAX_BYTES:
            raise ClientError("ERROR 1114 (HY000): The table is full" if self.kind == "mysql" else
                              "ERROR:  could not extend file: No space left on device")
        meta = {}
        for schema in _PER_DATABASE[self.kind]:
            meta.update(_rows_of(self.con, schema))
        system = {}
        for schema in _GLOBAL_SCHEMAS[self.kind]:
            system.update({k: v for k, v in _rows_of(self.con, schema).items() if k.split(".", 1)[1] not in _PG_PER_DATABASE_CATALOG})
        if self.name in self.server["dbs"]:  # accounts and settings are saved even with no database selected
            self.server["dbs"][self.name] = {"dump": dump, "meta": meta}
        self.server["system"] = system


# ── output ──────────────────────────────────────────────────────────────────

def _cell(value) -> str:
    return "NULL" if value is None else str(value)


def _mysql_table(columns, rows, batch: bool, header: bool) -> str:
    if not rows:
        return "" if batch else "Empty set (0.00 sec)"
    if batch:
        lines = ["\t".join(columns)] if header else []
        return "\n".join(lines + ["\t".join(_cell(v) for v in r) for r in rows])
    widths = [max(len(str(c)), *(len(_cell(r[i])) for r in rows)) for i, c in enumerate(columns)]
    rule = "+" + "+".join("-" * (w + 2) for w in widths) + "+"
    body = ["| " + " | ".join(_cell(v).rjust(w) if isinstance(v, (int, float)) else _cell(v).ljust(w) for v, w in zip(r, widths)) + " |"
            for r in rows]
    head = ["| " + " | ".join(str(c).ljust(w) for c, w in zip(columns, widths)) + " |", rule] if header else []
    return "\n".join([rule, *head, *body, rule])


def _pg_table(columns, rows, tuples_only: bool) -> str:
    shown = [["" if v is None else ("t" if v is True else "f" if v is False else str(v)) for v in r] for r in rows]
    widths = [max([len(str(c))] + [len(r[i]) for r in shown]) for i, c in enumerate(columns)]
    body = [" " + " | ".join(v.rjust(w) if isinstance(rows[n][i], (int, float)) else v.ljust(w)
                             for i, (v, w) in enumerate(zip(r, widths))).rstrip() for n, r in enumerate(shown)]
    if tuples_only:
        return "\n".join(body)
    head = [" " + " | ".join(str(c).center(w) for c, w in zip(columns, widths)).rstrip(), "+".join("-" * (w + 2) for w in widths)]
    return "\n".join([*head, *body, f"({len(rows)} row{'s' if len(rows) != 1 else ''})"])


def _pg_tag(text: str, result: dict) -> str:
    if result.get("tag"):
        return result["tag"]
    words = re.sub(r"(?s)--[^\n]*|/\*.*?\*/", " ", text).split()
    verb = words[0].upper() if words else ""
    count = result.get("changes", 0)
    if verb == "INSERT":
        return f"INSERT 0 {count}"
    if verb in ("UPDATE", "DELETE"):
        return f"{verb} {count}"
    if verb in ("CREATE", "DROP", "ALTER") and len(words) > 1:
        second = words[2] if words[1].upper() in ("UNIQUE", "OR", "TEMP", "TEMPORARY", "MATERIALIZED") and len(words) > 2 else words[1]
        return f"{verb} {second.upper()}"
    return verb


def _render(kind: str, text: str, result: dict, opts: dict) -> str:
    parts = list(result.get("notices") or [])
    if "columns" in result:
        rows = result["rows"][:MAX_ROWS]
        if kind == "mysql":
            parts.append(_mysql_table(result["columns"], rows, opts.get("batch", False), not opts.get("no_header")))
        else:
            parts.append(_pg_table(result["columns"], rows, opts.get("tuples_only", False)))
    elif kind == "mysql":
        if opts.get("interactive"):
            parts.append(f"Query OK, {result.get('changes', 0)} rows affected (0.00 sec)")
    else:
        parts.append(_pg_tag(text, result))
    if result.get("message"):
        parts.append(result["message"])
    return "\n".join(p for p in parts if p)


# ── a client session: statements across one or more databases ───────────────

_NEEDS_DATABASE = re.compile(r"(?is)^\s*(CREATE|DROP|ALTER|INSERT|UPDATE|DELETE|TRUNCATE|DESCRIBE|DESC|SHOW\s+(?:FULL\s+)?(?:TABLES|COLUMNS|INDEX))\b(?!\s+(?:USER|ROLE)\b)")


class Client:
    def __init__(self, state, kind: str, database: str | None, opts: dict):
        self.kind, self.opts = kind, opts
        self.server = _server(state, kind)
        self.db_name = database
        self._db: Database | None = None
        if database and database not in self.server["dbs"] and not (kind == "mysql" and database in _SYSTEM_DATABASES):
            raise ClientError(f"ERROR 1049 (42000): Unknown database '{database}'" if kind == "mysql" else
                              f'psql: error: FATAL:  database "{database}" does not exist', 1 if kind == "mysql" else 2)

    def db(self) -> Database:
        if self._db is None:
            self._db = Database(self.kind, self.server, self.db_name or "")
        return self._db

    def close(self) -> None:
        if self._db is not None:
            self._db.save()
            self._db = None

    def use(self, name: str) -> str:
        if name not in self.server["dbs"] and not (self.kind == "mysql" and name in _SYSTEM_DATABASES):
            raise ClientError(f"ERROR 1049 (42000): Unknown database '{name}'" if self.kind == "mysql" else
                              f'\\connect: FATAL:  database "{name}" does not exist')
        self.close()
        self.db_name = name
        return "Database changed" if self.kind == "mysql" else f'You are now connected to database "{name}" as user "postgres".'

    def database_statement(self, text: str) -> str | None:
        """CREATE / DROP / USE / list: the statements about databases themselves, which live above one SQLite database."""
        bare = re.sub(r"(?s)--[^\n]*|/\*.*?\*/", " ", text).strip().rstrip(";").strip()
        dbs = self.server["dbs"]
        mysql = self.kind == "mysql"
        match = re.match(rf"(?is)^CREATE\s+(?:DATABASE|SCHEMA)\s+(IF\s+NOT\s+EXISTS\s+)?{_NAME}", bare) if mysql else \
            re.match(rf"(?is)^CREATE\s+DATABASE\s+(){_NAME}", bare)
        if match:
            name = match.group(2)
            if name in dbs:
                if match.group(1):
                    return ""
                raise ClientError(f"ERROR 1007 (HY000): Can't create database '{name}'; database exists" if mysql else
                                  f'ERROR:  database "{name}" already exists')
            if len(dbs) >= 20:
                raise ClientError("ERROR:  too many databases for this lab server")
            dbs[name] = {}
            return ("Query OK, 1 row affected (0.00 sec)" if self.opts.get("interactive") else "") if mysql else "CREATE DATABASE"
        match = re.match(rf"(?is)^DROP\s+(?:DATABASE|SCHEMA)\s+(IF\s+EXISTS\s+)?{_NAME}", bare) if mysql else \
            re.match(rf"(?is)^DROP\s+DATABASE\s+(IF\s+EXISTS\s+)?{_NAME}", bare)
        if match:
            name = match.group(2)
            if name not in dbs:
                if match.group(1):
                    return ""
                raise ClientError(f"ERROR 1008 (HY000): Can't drop database '{name}'; database doesn't exist" if mysql else
                                  f'ERROR:  database "{name}" does not exist')
            if not mysql and name == self.db_name:
                raise ClientError("ERROR:  cannot drop the currently open database")
            if name == self.db_name:
                self._db, self.db_name = None, None
            del dbs[name]
            return ("Query OK, 0 rows affected (0.00 sec)" if self.opts.get("interactive") else "") if mysql else "DROP DATABASE"
        if mysql:
            match = re.match(rf"(?is)^USE\s+{_NAME}$", bare)
            if match:
                return self.use(match.group(1))
            if re.match(r"(?is)^SHOW\s+(DATABASES|SCHEMAS)$", bare):
                names = sorted({*_SYSTEM_DATABASES, *dbs})
                return _render(self.kind, bare, {"columns": ["Database"], "rows": [[n] for n in names]}, self.opts)
            if re.match(r"(?is)^SELECT\s+DATABASE\(\)$", bare):
                return _render(self.kind, bare, {"columns": ["DATABASE()"], "rows": [[self.db_name]]}, self.opts)
            return None
        match = re.match(rf"(?is)^\\(?:c|connect)\s+{_NAME}", bare)
        if match:
            return self.use(match.group(1))
        if re.match(r"(?i)^\\l\+?$", bare):
            return _pg_table(["Name", "Owner", "Encoding"], [[n, "postgres", "UTF8"] for n in sorted(dbs)], False)
        return None

    def run(self, source: str) -> tuple[list[str], int]:
        out: list[str] = []
        for stmt in split_statements(source, self.kind)[:400]:
            try:
                answer = self.database_statement(stmt.text)
                if answer is None:
                    if self.kind == "mysql" and not self.db_name and _NEEDS_DATABASE.match(stmt.text):
                        raise ClientError("ERROR 1046 (3D000): No database selected")
                    result = self.db().execute(stmt)
                    if "columns" in result and self.db_name:
                        result["columns"] = [str(c).replace("Tables_in_lab", f"Tables_in_{self.db_name}") for c in result["columns"]]
                    answer = _render(self.kind, stmt.text, result, {**self.opts, "batch": self.opts.get("batch") and not stmt.vertical})
                if answer:
                    out.append(answer)
            except ClientError as exc:
                out.append(exc.message)
                if self.kind == "mysql":
                    return out, 1  # the mysql client stops a script at the first error; psql carries on
                if self.opts.get("stop_on_error"):
                    return out, 3
                self.opts["failed"] = True
        return out, 1 if self.opts.pop("failed", False) else 0


# ── argument parsing ────────────────────────────────────────────────────────

def _parse(args: list[str], values: str, long_values: dict) -> tuple[dict, list[str]]:
    opts: dict = {}
    rest: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a.startswith("--"):
            name, eq, val = a[2:].partition("=")
            if name in long_values:
                if not eq:
                    i += 1
                    val = args[i] if i < len(args) else ""
                opts[long_values[name]] = val
            else:
                opts[name] = val if eq else True
        elif a.startswith("-") and len(a) > 1:
            letter = a[1]
            if letter in values:
                val = a[2:]
                if not val:
                    i += 1
                    val = args[i] if i < len(args) else ""
                opts[letter] = val
            elif letter == "p" and values.count("p") == 0:
                opts["p"] = a[2:]  # mysql -pSECRET: the password is attached or prompted, never the next word
            else:
                for flag in a[1:]:
                    opts[flag] = True
        else:
            rest.append(a)
        i += 1
    return opts, rest


def _stdin(shell) -> str | None:
    return getattr(shell, "_stdin", None)


def _read_file(shell, path: str, prog: str) -> str:
    text = shell.state.read_file(path)
    if text is None:
        raise ClientError(f"{prog}: {path}: No such file or directory")
    return text


def _finish(out: list[str], code: int) -> CmdOut:
    return CmdOut("\n".join(x for x in out if x), code)


# ── mysql ───────────────────────────────────────────────────────────────────

def mysql(shell, argv: list[str]) -> CmdOut:
    opts, rest = _parse(argv[1:], "uhPDeS", {"user": "u", "host": "h", "port": "P", "database": "D", "execute": "e", "socket": "S"})
    state = _target(shell, "mysql", opts.get("h"))
    piped = bool(getattr(shell, "_piped_stage", False))
    out_opts = {"batch": bool(opts.get("B") or opts.get("batch") or opts.get("s") or opts.get("silent") or piped),
                "no_header": bool(opts.get("N") or opts.get("skip-column-names"))}
    database = opts.get("D") or (rest[0] if rest else None)
    source = opts.get("e")
    if source is None:
        source = _stdin(shell)
        if source is not None:
            out_opts["batch"] = True
    client = Client(state, "mysql", database, out_opts)
    if source is None:
        _store(shell.state)["repl"] = {"prog": "mysql", "db": database, "host": opts.get("h"), "buf": "", "txn": []}
        return CmdOut("Welcome to the MySQL monitor. Commands end with ; or \\g. Type 'exit' to leave.\n", 0)
    out, code = client.run(source)
    client.close()
    return _finish(out, code)


def mysqladmin(shell, argv: list[str]) -> CmdOut:
    opts, rest = _parse(argv[1:], "uhPS", {"user": "u", "host": "h", "port": "P", "socket": "S"})
    command = rest[0] if rest else "ping"
    try:
        state = _target(shell, "mysql", opts.get("h"))
    except ClientError:
        return CmdOut("mysqladmin: connect to server failed\nerror: 'Can't connect to MySQL server'", 1)
    if command == "ping":
        return CmdOut("mysqld is alive", 0)
    if command == "status":
        return CmdOut("Uptime: 3600  Threads: 1  Questions: 2  Slow queries: 0  Open tables: 4", 0)
    if command in ("create", "drop") and len(rest) > 1:
        client = Client(state, "mysql", None, {})
        out, code = client.run(f"{command.upper()} DATABASE `{rest[1]}`")
        return _finish(out, code)
    return CmdOut(f"mysqladmin: Unknown command: '{command}'", 1)


def _ident(kind: str, name: str) -> str:
    return f"`{name}`" if kind == "mysql" else _quote(name)


def _literal(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, bytes):
        return "X'" + value.hex() + "'"
    return "'" + str(value).replace("'", "''") + "'"


def _dump_sql(db: Database, only: list[str]) -> list[str]:
    con, kind = db.con, db.kind
    out: list[str] = []
    names = _tables(con, "main")
    missing = [t for t in only if t not in names]
    if missing:
        raise ClientError(f"mysqldump: Couldn't find table: \"{missing[0]}\"" if kind == "mysql" else
                          f"pg_dump: error: no matching tables were found", 6 if kind == "mysql" else 1)
    types = {}
    if kind == "mysql":
        types = {(t, c): ty for t, c, ty in con.execute("SELECT tbl, col, type FROM __lab.col_types")}
    for table in only or names:
        columns = con.execute(f"PRAGMA main.table_info({_quote(table)})").fetchall()
        key = [c[1] for c in sorted((c for c in columns if c[5]), key=lambda c: c[5])]
        defs = []
        for _cid, name, ctype, notnull, default, _pk in columns:
            line = f"  {_ident(kind, name)} {types.get((table, name)) or ctype or 'TEXT'}"
            line += " NOT NULL" if notnull else ""
            line += f" DEFAULT {default}" if default is not None else ""
            defs.append(line)
        if key:
            defs.append(f"  PRIMARY KEY ({', '.join(_ident(kind, k) for k in key)})")
        if kind == "mysql":
            out.append(f"DROP TABLE IF EXISTS {_ident(kind, table)};")
        out.append(f"CREATE TABLE {_ident(kind, table)} (\n" + ",\n".join(defs) + "\n);")
        for row in con.execute(f"SELECT * FROM main.{_quote(table)}"):
            out.append(f"INSERT INTO {_ident(kind, table)} VALUES ({', '.join(_literal(v) for v in row)});")
        for _seq, index, unique, origin, _partial in con.execute(f"PRAGMA main.index_list({_quote(table)})").fetchall():
            if origin == "pk":
                continue
            cols = [r[2] for r in con.execute(f"PRAGMA main.index_info({_quote(index)})")]
            name = index if origin == "c" else f"{table}_{'_'.join(cols)}_key"
            out.append(f"CREATE {'UNIQUE ' if unique else ''}INDEX {_ident(kind, name)} ON {_ident(kind, table)} "
                       f"({', '.join(_ident(kind, c) for c in cols)});")
    if not only:
        for (sql,) in con.execute("SELECT sql FROM main.sqlite_master WHERE type IN ('view','trigger') AND sql IS NOT NULL"):
            out.append(sql.rstrip(";") + ";")
    return out


def mysqldump(shell, argv: list[str]) -> CmdOut:
    opts, rest = _parse(argv[1:], "uhPSr", {"user": "u", "host": "h", "port": "P", "socket": "S", "result-file": "r"})
    state = _target(shell, "mysql", opts.get("h"))
    server = _server(state, "mysql")
    everything = bool(opts.get("A") or opts.get("all-databases"))
    with_create = everything or bool(opts.get("B") or opts.get("databases"))
    if not everything and not rest:
        return CmdOut("Usage: mysqldump [OPTIONS] database [tables]\nOR     mysqldump [OPTIONS] --databases DB1 [DB2 DB3...]\n"
                      "OR     mysqldump [OPTIONS] --all-databases [OPTIONS]", 1)
    names = sorted(server["dbs"]) if everything else rest if with_create else rest[:1]
    only = [] if with_create else rest[1:]
    out = ["-- MySQL dump"]
    for name in names:
        if name not in server["dbs"]:
            return CmdOut(f"mysqldump: Got error: 1049: Unknown database '{name}' when selecting the database", 2)
        db = Database("mysql", server, name)
        if with_create:
            out += [f"CREATE DATABASE IF NOT EXISTS `{name}`;", f"USE `{name}`;"]
        out += _dump_sql(db, only)
    out.append("-- Dump completed")
    if opts.get("r"):
        shell.state.write_file(opts["r"], "\n".join(out) + "\n")
        return CmdOut("", 0)
    return CmdOut("\n".join(out), 0)


# ── postgresql ──────────────────────────────────────────────────────────────

def psql(shell, argv: list[str]) -> CmdOut:
    opts, rest = _parse(argv[1:], "Uhpdcfv", {"username": "U", "host": "h", "port": "p", "dbname": "d", "command": "c", "file": "f"})
    state = _target(shell, "postgresql", opts.get("h"))
    database = opts.get("d") or (rest[0] if rest else "postgres")
    out_opts = {"tuples_only": bool(opts.get("t") or opts.get("tuples-only")),
                "stop_on_error": str(opts.get("v", "")).upper() in ("ON_ERROR_STOP=1", "ON_ERROR_STOP=ON")}
    if opts.get("l") or opts.get("list"):
        client = Client(state, "postgresql", None, out_opts)
        return CmdOut(client.database_statement("\\l") or "", 0)
    source = opts.get("c")
    if source is None and opts.get("f"):
        source = _read_file(shell, opts["f"], "psql")
    if source is None:
        source = _stdin(shell)
    client = Client(state, "postgresql", database, out_opts)
    if source is None:
        _store(shell.state)["repl"] = {"prog": "psql", "db": database, "host": opts.get("h"), "buf": "", "txn": []}
        return CmdOut('psql (15.3)\nType "help" for help.\n', 0)
    out, code = client.run(source)
    client.close()
    return _finish(out, code)


def pg_isready(shell, argv: list[str]) -> CmdOut:
    opts, _rest = _parse(argv[1:], "Uhpd", {"host": "h", "port": "p", "dbname": "d", "username": "U"})
    host = opts.get("h") or "/var/run/postgresql"
    try:
        _target(shell, "postgresql", opts.get("h"))
    except ClientError:
        return CmdOut(f"{host}:{opts.get('p') or 5432} - no response", 2)
    return CmdOut(f"{host}:{opts.get('p') or 5432} - accepting connections", 0)


def createdb(shell, argv: list[str]) -> CmdOut:
    return _database_tool(shell, argv, "createdb", "CREATE DATABASE")


def dropdb(shell, argv: list[str]) -> CmdOut:
    return _database_tool(shell, argv, "dropdb", "DROP DATABASE")


def _database_tool(shell, argv: list[str], prog: str, verb: str) -> CmdOut:
    opts, rest = _parse(argv[1:], "Uhp", {"username": "U", "host": "h", "port": "p"})
    state = _target(shell, "postgresql", opts.get("h"))
    if not rest:
        return CmdOut(f"{prog}: error: missing required argument database name", 1)
    client = Client(state, "postgresql", None, {})
    try:
        client.database_statement(f'{verb} "{rest[0]}"')
    except ClientError as exc:
        return CmdOut(f"{prog}: error: {exc.message}", 1)
    return CmdOut("", 0)


def pg_dump(shell, argv: list[str]) -> CmdOut:
    opts, rest = _parse(argv[1:], "Uhpdtf", {"username": "U", "host": "h", "port": "p", "dbname": "d", "table": "t", "file": "f"})
    state = _target(shell, "postgresql", opts.get("h"))
    name = opts.get("d") or (rest[0] if rest else "postgres")
    server = _server(state, "postgresql")
    if name not in server["dbs"]:
        return CmdOut(f'pg_dump: error: connection to server failed: FATAL:  database "{name}" does not exist', 1)
    db = Database("postgresql", server, name)
    text = "\n".join(["--", "-- PostgreSQL database dump", "--", *_dump_sql(db, [opts["t"]] if opts.get("t") else []),
                      "-- PostgreSQL database dump complete"])
    if opts.get("f"):
        shell.state.write_file(opts["f"], text + "\n")
        return CmdOut("", 0)
    return CmdOut(text, 0)


# ── sqlite3 ─────────────────────────────────────────────────────────────────

def _sqlite_open(shell, path: str) -> Database:
    db = Database("sqlite", None, path)
    if path == ":memory:":
        return db
    if shell.state.is_dir(path):
        raise ClientError(f'Error: unable to open database "{path}": unable to open database file')
    text = shell.state.read_file(path)
    if text:
        if not text.startswith(SQLITE_MAGIC):
            raise ClientError("Error: file is not a database")
        try:
            db.con.executescript(text[len(SQLITE_MAGIC):])
        except sqlite3.Error:
            raise ClientError("Error: database disk image is malformed")
    return db


def _sqlite_run(db: Database, source: str, opts: dict) -> tuple[list[str], int]:
    out: list[str] = []
    buf: list[str] = []

    def flush() -> None:
        for stmt in split_statements("\n".join(buf), "sqlite"):
            result = db.execute(stmt)
            if "columns" in result:
                rows = [["" if v is None else str(v) for v in r] for r in result["rows"][:MAX_ROWS]]
                if opts.get("header"):
                    out.append("|".join(result["columns"]))
                out.extend("|".join(r) for r in rows)
        buf.clear()

    try:
        for line in source.split("\n"):
            word = line.strip().split()
            if not word or not word[0].startswith("."):
                buf.append(line)
                continue
            flush()
            command = word[0]
            if command in (".tables",):
                names = [r[0] for r in db.con.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name")]
                if names:
                    out.append("  ".join(names))
            elif command in (".schema",):
                out.extend(r[0] + ";" for r in db.con.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND (? = '' OR tbl_name = ?)",
                                                             (word[1] if len(word) > 1 else "",) * 2))
            elif command == ".dump":
                out.append(db.dump())
            elif command in (".headers", ".header"):
                opts["header"] = word[1:] == ["on"]
            elif command in (".quit", ".exit"):
                break
            else:
                raise ClientError(f'Error: unknown command or invalid arguments:  "{command[1:]}". Enter ".help" for help')
        flush()
    except ClientError as exc:
        message = exc.message
        out.append(message if message.startswith("Error") else f"Error: {message}")
        return out, 1
    return out, 0


def _sqlite_save(shell, db: Database, path: str) -> None:
    if path == ":memory:":
        return
    if db.con.in_transaction:
        db.con.execute("ROLLBACK")
    dump = db.dump()
    if len(dump) > MAX_BYTES:
        raise ClientError("Error: database or disk is full")
    if shell.state.read_file(path) is None and not _tables(db.con, "main"):
        return  # like sqlite3, a new database file appears with its first change
    shell.state.write_file(path, SQLITE_MAGIC + dump)


def sqlite3_cli(shell, argv: list[str]) -> CmdOut:
    args = list(argv[1:])
    opts = {"header": "-header" in args}
    args = [a for a in args if a not in ("-header", "-batch", "-bail")]
    if args[:1] == ["-version"]:
        return CmdOut(sqlite3.sqlite_version, 0)
    path = args[0] if args else ":memory:"
    db = _sqlite_open(shell, path)
    source = "\n".join(args[1:]) if len(args) > 1 else _stdin(shell)
    if source is None:
        _store(shell.state)["repl"] = {"prog": "sqlite3", "db": path, "host": None, "buf": "", "txn": []}
        return CmdOut(f"SQLite version {sqlite3.sqlite_version}\nEnter \".help\" for usage hints.\n", 0)
    out, code = _sqlite_run(db, source, opts)
    _sqlite_save(shell, db, path)
    return _finish(out, code)


# ── interactive prompt ──────────────────────────────────────────────────────

def in_client(state) -> bool:
    return bool(state.__dict__.get("lx", {}).get("db", {}).get("repl"))


def prompt(state) -> str:
    repl = _store(state)["repl"]
    more = bool(repl.get("buf"))
    if repl["prog"] == "mysql":
        return "    -> " if more else "mysql> "
    if repl["prog"] == "psql":
        return f"{repl['db']}{'-' if more else '='}# "
    return "   ...> " if more else "sqlite> "


def repl_line(shell, line: str) -> str:
    """A line typed at the mysql>, postgres=# or sqlite> prompt."""
    store = _store(shell.state)
    repl = store["repl"]
    prog = repl["prog"]
    word = line.strip()
    shell.state.last_exit_code = 0
    if not repl.get("buf") and word.rstrip(";").lower() in ("exit", "quit", "\\q", ".exit", ".quit"):
        store["repl"] = None
        return "Bye" if prog == "mysql" else ""
    if not word:
        return ""
    meta = word.startswith("\\") or (prog == "sqlite3" and word.startswith(".")) or (prog == "mysql" and re.match(r"(?i)^use\s+\S+", word))
    buf = f"{repl['buf']}\n{line}" if repl.get("buf") else line
    if not meta and not re.search(r"(;|\\[gG])\s*$", word):
        repl["buf"] = buf
        return ""
    repl["buf"] = ""
    try:
        if prog == "sqlite3":
            db = _sqlite_open(shell, repl["db"])
            out, code = _sqlite_run(db, "\n".join([*repl["txn"], buf]), {})
        else:
            kind = "mysql" if prog == "mysql" else "postgresql"
            client = Client(_target(shell, kind, repl.get("host")), kind, repl.get("db"), {"interactive": True})
            if repl["txn"]:
                client.run("\n".join(repl["txn"]))  # the open transaction, seen only by this session until COMMIT
            out, code = client.run(buf)
        opened = re.match(r"(?i)^\s*(BEGIN|START\s+TRANSACTION)\b", buf)
        ended = re.match(r"(?i)^\s*(COMMIT|ROLLBACK|END)\b", buf)
        if ended:
            repl["txn"] = []
        elif opened or repl["txn"]:
            if code == 0:
                repl["txn"] = [*repl["txn"], buf]
        if prog == "sqlite3":
            _sqlite_save(shell, db, repl["db"])
        else:
            client.close()
            repl["db"] = client.db_name
    except ClientError as exc:
        shell.state.last_exit_code = exc.code
        return exc.message
    shell.state.last_exit_code = code
    return "\n".join(x for x in out if x)


COMMANDS = {"mysql": mysql, "mariadb": mysql, "mysqladmin": mysqladmin, "mysqldump": mysqldump, "psql": psql,
            "pg_isready": pg_isready, "pg_dump": pg_dump, "createdb": createdb, "dropdb": dropdb, "sqlite3": sqlite3_cli}


def run(shell, argv: list[str]) -> CmdOut:
    try:
        return COMMANDS[argv[0]](shell, argv)
    except ClientError as exc:
        return CmdOut(exc.message, exc.code)
