"""MySQL / PostgreSQL dialect layer for the SQL labs (stand-in engine on SQLite).

SQL labs are executed on stdlib ``sqlite3`` (see ``code_exec.py``). This module makes a lab that declares
``coding_spec.dialect: mysql`` or ``postgresql`` behave like that server where it honestly can, and says so where it cannot:

* statements are translated when SQLite has a direct equivalent (AUTO_INCREMENT, ``::`` casts, ON DUPLICATE KEY, SERIAL ...);
* syntax that belongs to the OTHER engine, or to SQLite alone, is rejected with that engine's own error text
  (``ERROR 1064 (42000)`` for MySQL, ``ERROR:  syntax error at or near`` for PostgreSQL) instead of silently working;
* administration statements (SHOW PROCESSLIST, KILL, SET GLOBAL, SHOW REPLICA STATUS, CREATE USER/GRANT, ALTER SYSTEM,
  pg_terminate_backend, VACUUM, replication slots ...) act on small *state tables* that mimic information_schema,
  performance_schema, mysql.*, pg_catalog and pg_stat_*. They are in attached in-memory schemas, never in the lab's own database;
* lab-specific consequences (a killed blocker lets the waiter run, a purged binlog breaks the replica) are written by the lab
  as TEMP triggers over those state tables.

This file must stay stdlib-only and self-contained: the grading harness embeds its source text verbatim into the sandbox.
"""
import re
import sqlite3

MYSQL_VERSION = "8.0.36-stand-in"
PG_VERSION = "PostgreSQL 16.2 (FixitLab stand-in on SQLite)"


def _utcnow():
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def _utcfromts(v):
    import datetime
    return datetime.datetime.fromtimestamp(v, datetime.timezone.utc).replace(tzinfo=None)


class SqlError(Exception):
    """An engine-style error: ``message`` is already formatted the way the real client prints it."""

    def __init__(self, message, code=None):
        Exception.__init__(self, message)
        self.message = message
        self.code = code


# ----------------------------------------------------------------------------------------------------------------------
# lexing helpers
# ----------------------------------------------------------------------------------------------------------------------
def segments(sql, dialect):
    """Split SQL text into (kind, text) pieces: 'code', 'str', 'ident', 'comment'. Concatenating the texts gives ``sql`` back."""
    out, i, n, buf = [], 0, len(sql), []

    def flush():
        if buf:
            out.append(("code", "".join(buf)))
            del buf[:]

    while i < n:
        c = sql[i]
        two = sql[i:i + 2]
        if two == "--" and (dialect != "mysql" or sql[i + 2:i + 3] in (" ", "\t", "\n", "")):
            j = sql.find("\n", i)
            j = n if j < 0 else j
            flush(); out.append(("comment", sql[i:j])); i = j
        elif c == "#" and dialect == "mysql":
            j = sql.find("\n", i)
            j = n if j < 0 else j
            flush(); out.append(("comment", sql[i:j])); i = j
        elif two == "/*":
            j = sql.find("*/", i + 2)
            j = n if j < 0 else j + 2
            flush(); out.append(("comment", sql[i:j])); i = j
        elif c == "'" or (c == '"' and dialect == "mysql"):
            j = i + 1
            while j < n:
                if sql[j] == "\\" and dialect == "mysql":
                    j += 2
                    continue
                if sql[j] == c:
                    if sql[j + 1:j + 2] == c:
                        j += 2
                        continue
                    break
                j += 1
            flush(); out.append(("str", sql[i:j + 1])); i = j + 1
        elif c == '"' or c == "`":
            j = sql.find(c, i + 1)
            j = n - 1 if j < 0 else j
            flush(); out.append(("ident", sql[i:j + 1])); i = j + 1
        elif c == "$" and dialect == "postgresql" and re.match(r"\$[A-Za-z_]*\$", sql[i:]):
            tag = re.match(r"\$[A-Za-z_]*\$", sql[i:]).group(0)
            j = sql.find(tag, i + len(tag))
            j = n if j < 0 else j + len(tag)
            flush(); out.append(("str", sql[i:j])); i = j
        else:
            buf.append(c); i += 1
    flush()
    return out


def code_only(sql, dialect):
    """The statement with comments removed and string/identifier bodies blanked (for keyword detection)."""
    parts = []
    for kind, text in segments(sql, dialect):
        if kind == "comment":
            parts.append(" ")
        elif kind in ("str", "ident"):
            parts.append("'" + "_" * max(0, len(text) - 2) + "'" if kind == "str" else text)
        else:
            parts.append(text)
    return "".join(parts)


def sub_code(sql, dialect, pattern, repl, flags=re.I):
    """re.sub on the code segments only (strings, quoted identifiers and comments are left alone)."""
    rx = re.compile(pattern, flags)
    return "".join(rx.sub(repl, t) if k == "code" else t for k, t in segments(sql, dialect))


def mask(sql, dialect):
    """Replace strings, quoted identifiers and comments by placeholders (\x00N\x00) so a regex can treat them as operands."""
    table, out = [], []
    for kind, text in segments(sql, dialect):
        if kind == "code":
            out.append(text)
        else:
            table.append(text)
            out.append("\x00%d\x00" % (len(table) - 1))
    return "".join(out), table


def unmask(text, table):
    return re.sub(r"\x00(\d+)\x00", lambda m: table[int(m.group(1))], text)


def sub_all(sql, dialect, pattern, repl, flags=re.I):
    """Like sub_code, but string literals become single operands (so ``'12.5'::numeric`` can be rewritten)."""
    masked, table = mask(sql, dialect)
    return unmask(re.sub(pattern, repl, masked, flags=flags), table)


def has_code(sql, dialect, pattern, flags=re.I):
    return any(re.search(pattern, t, flags) for k, t in segments(sql, dialect) if k == "code")


class Stmt(object):
    def __init__(self, text, vertical=False, meta=False):
        self.text, self.vertical, self.meta = text, vertical, meta


def split_statements(src, dialect="sqlite"):
    """Split a script into statements. ';' ends one unless it is inside a trigger body; mysql also honours ``\\G``, psql
    treats a line that starts with a backslash as a meta-command, and ``DELIMITER`` is understood for mysql."""
    out, buf, delim = [], "", ";"
    lines = src.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        stripped = line.strip()
        if not buf.strip():
            if dialect == "postgresql" and stripped.startswith("\\") and stripped[:2] not in ("\\\\",):
                out.append(Stmt(stripped, meta=True))
                buf = ""
                continue
            if dialect == "mysql" and (stripped.startswith("\\!") or re.match(r"(?i)^system\s+\S", stripped)):
                out.append(Stmt(stripped, meta=True))
                buf = ""
                continue
            m = re.match(r"(?i)delimiter\s+(\S+)\s*$", stripped)
            if dialect == "mysql" and m:
                delim = m.group(1)
                continue
        if dialect == "mysql" and re.search(r"\\[Gg]\s*$", line) and not buf.strip().endswith("'"):
            text = (buf + "\n" + re.sub(r"\\[Gg]\s*$", "", line)).strip() if buf.strip() else re.sub(r"\\[Gg]\s*$", "", line).strip()
            if text:
                out.append(Stmt(text, vertical=True))
            buf = ""
            continue
        buf = buf + ("\n" if buf else "") + line
        if delim != ";":
            if buf.rstrip().endswith(delim):
                text = buf.rstrip()[: -len(delim)].strip()
                if text:
                    out.append(Stmt(text))
                buf = ""
            continue
        # scan for statement terminators outside strings/comments (a trigger body's inner ';' does not end the statement)
        while True:
            cut = -1
            is_trigger = bool(re.search(r"(?i)\bcreate\s+(temp\w*\s+)?trigger\b", buf))
            for pos in _terminators(buf, dialect):
                if not is_trigger or sqlite3.complete_statement(buf[: pos + 1]):
                    cut = pos
                    break
            if cut < 0:
                break
            piece = buf[: cut + 1]
            text = piece.strip().rstrip(";").strip()
            if text and (re.sub(r"(?s)--[^\n]*|/\*.*?\*/", "", text).strip()):
                out.append(Stmt(text))
            buf = buf[cut + 1:]
    tail = buf.strip().rstrip(";").strip()
    if tail and re.sub(r"(?s)--[^\n]*|/\*.*?\*/", "", tail).strip():
        out.append(Stmt(tail))
    return out


def _terminators(buf, dialect):
    """Positions of every ';' that is outside strings, quoted identifiers and comments."""
    pos = 0
    for kind, text in segments(buf, dialect):
        if kind == "code":
            k = text.find(";")
            while k >= 0:
                yield pos + k
                k = text.find(";", k + 1)
        pos += len(text)


def split_top(text, sep=","):
    """Split on `sep` at parenthesis depth 0, respecting quotes."""
    parts, depth, cur, i = [], 0, [], 0
    while i < len(text):
        c = text[i]
        if c in "'\"`":
            j = i + 1
            while j < len(text) and text[j] != c:
                j += 1
            cur.append(text[i:j + 1]); i = j + 1
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        if c == sep and depth == 0:
            parts.append("".join(cur)); cur = []
        else:
            cur.append(c)
        i += 1
    parts.append("".join(cur))
    return parts


def q(s):
    return "'" + str(s).replace("'", "''") + "'"


def lit(v):
    if v is None:
        return "NULL"
    if isinstance(v, (int, float)):
        return repr(v)
    return q(v)


def parse_size(v):
    m = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*([KMGT]?)B?\s*$", str(v), re.I)
    if not m:
        return None
    mult = {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}[m.group(2).upper()]
    return int(float(m.group(1)) * mult)


# ----------------------------------------------------------------------------------------------------------------------
# state tables (what the admin statements act on)
# ----------------------------------------------------------------------------------------------------------------------
_MYSQL_SCHEMAS = ("information_schema", "performance_schema", "mysql", "sys", "__lab")
_PG_SCHEMAS = ("pg_catalog", "information_schema", "__lab")

_MYSQL_DDL = """
CREATE TABLE information_schema.processlist (ID INTEGER PRIMARY KEY, USER TEXT, HOST TEXT, DB TEXT, COMMAND TEXT, TIME INTEGER, STATE TEXT, INFO TEXT);
CREATE TABLE information_schema.innodb_trx (trx_id INTEGER, trx_state TEXT, trx_started TEXT, trx_mysql_thread_id INTEGER, trx_query TEXT, trx_rows_locked INTEGER, trx_tables_locked INTEGER);
CREATE TABLE information_schema.tables (TABLE_SCHEMA TEXT, TABLE_NAME TEXT, TABLE_TYPE TEXT, ENGINE TEXT, TABLE_ROWS INTEGER, TABLE_COLLATION TEXT);
CREATE TABLE information_schema.columns (TABLE_SCHEMA TEXT, TABLE_NAME TEXT, COLUMN_NAME TEXT, ORDINAL_POSITION INTEGER, COLUMN_DEFAULT TEXT, IS_NULLABLE TEXT, DATA_TYPE TEXT, COLUMN_TYPE TEXT, COLUMN_KEY TEXT, CHARACTER_SET_NAME TEXT);
CREATE TABLE information_schema.statistics (TABLE_SCHEMA TEXT, TABLE_NAME TEXT, NON_UNIQUE INTEGER, INDEX_NAME TEXT, SEQ_IN_INDEX INTEGER, COLUMN_NAME TEXT);
CREATE TABLE performance_schema.global_variables (VARIABLE_NAME TEXT PRIMARY KEY, VARIABLE_VALUE TEXT);
CREATE TABLE performance_schema.global_status (VARIABLE_NAME TEXT PRIMARY KEY, VARIABLE_VALUE TEXT);
CREATE TABLE performance_schema.events_statements_summary_by_digest (SCHEMA_NAME TEXT, DIGEST_TEXT TEXT, COUNT_STAR INTEGER, SUM_TIMER_WAIT INTEGER, AVG_TIMER_WAIT INTEGER, SUM_ROWS_EXAMINED INTEGER, SUM_ROWS_SENT INTEGER, SUM_NO_INDEX_USED INTEGER, SUM_CREATED_TMP_DISK_TABLES INTEGER, SUM_LOCK_TIME INTEGER, FIRST_SEEN TEXT, LAST_SEEN TEXT);
CREATE TABLE mysql.user (Host TEXT, User TEXT, plugin TEXT DEFAULT 'caching_sha2_password', authentication_string TEXT DEFAULT '', account_locked TEXT DEFAULT 'N', password_expired TEXT DEFAULT 'N', max_user_connections INTEGER DEFAULT 0, PRIMARY KEY (Host, User));
CREATE TABLE mysql.privs (user TEXT, host TEXT, level TEXT, db TEXT, tbl TEXT, privilege TEXT, grantable INTEGER DEFAULT 0);
CREATE TABLE sys.innodb_lock_waits (wait_started TEXT, wait_age_secs INTEGER, locked_table TEXT, waiting_pid INTEGER, waiting_query TEXT, blocking_pid INTEGER, blocking_query TEXT);
CREATE TABLE __lab.var_meta (name TEXT PRIMARY KEY, dynamic INTEGER DEFAULT 1, min_value REAL, max_value REAL, kind TEXT DEFAULT 'str');
CREATE TABLE __lab.pending_restart (name TEXT PRIMARY KEY, value TEXT);
CREATE TABLE __lab.replica_status (Replica_IO_State TEXT, Source_Host TEXT, Source_User TEXT, Source_Password TEXT, Source_Port INTEGER, Source_Log_File TEXT, Read_Source_Log_Pos INTEGER, Relay_Log_File TEXT, Replica_IO_Running TEXT, Replica_SQL_Running TEXT, Last_Errno INTEGER, Last_Error TEXT, Skip_Counter INTEGER DEFAULT 0, Seconds_Behind_Source INTEGER, Last_IO_Errno INTEGER, Last_IO_Error TEXT, Last_SQL_Errno INTEGER, Last_SQL_Error TEXT, Auto_Position INTEGER DEFAULT 0, Executed_Gtid_Set TEXT, Retrieved_Gtid_Set TEXT);
CREATE TABLE __lab.binlogs (Log_name TEXT PRIMARY KEY, File_size INTEGER, Encrypted TEXT DEFAULT 'No');
CREATE TABLE __lab.warnings (Level TEXT, Code INTEGER, Message TEXT);
CREATE TABLE __lab.server_state (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE __lab.col_types (tbl TEXT, col TEXT, type TEXT, extra TEXT, PRIMARY KEY (tbl, col));
"""

# (name, value, dynamic, min, max, kind)
_MYSQL_VARS = [
    ("max_connections", "151", 1, 1, 100000, "int"), ("max_user_connections", "0", 1, 0, 4294967295, "int"),
    ("wait_timeout", "28800", 1, 1, 31536000, "int"), ("interactive_timeout", "28800", 1, 1, 31536000, "int"),
    ("max_connect_errors", "100", 1, 1, 4294967295, "int"), ("max_allowed_packet", "67108864", 1, 1024, 1073741824, "size"),
    ("innodb_buffer_pool_size", "134217728", 1, 5242880, 9223372036854775807, "size"), ("innodb_log_file_size", "50331648", 0, 4194304, 549755813888, "size"),
    ("innodb_flush_log_at_trx_commit", "1", 1, 0, 2, "int"), ("innodb_lock_wait_timeout", "50", 1, 1, 1073741824, "int"),
    ("innodb_deadlock_detect", "ON", 1, None, None, "bool"), ("innodb_file_per_table", "ON", 1, None, None, "bool"),
    ("tmp_table_size", "16777216", 1, 1024, 18446744073709551615, "size"), ("max_heap_table_size", "16777216", 1, 16384, 18446744073709551615, "size"),
    ("sort_buffer_size", "262144", 1, 32768, 18446744073709551615, "size"), ("join_buffer_size", "262144", 1, 128, 18446744073709551615, "size"),
    ("slow_query_log", "OFF", 1, None, None, "bool"), ("long_query_time", "10", 1, 0, 31536000, "num"),
    ("log_queries_not_using_indexes", "OFF", 1, None, None, "bool"), ("general_log", "OFF", 1, None, None, "bool"),
    ("log_bin", "OFF", 0, None, None, "bool"), ("server_id", "1", 1, 0, 4294967295, "int"), ("binlog_format", "ROW", 1, None, None, "enum"),
    ("binlog_expire_logs_seconds", "2592000", 1, 0, 4294967295, "int"), ("sync_binlog", "1", 1, 0, 4294967295, "int"),
    ("gtid_mode", "OFF", 1, None, None, "enum"), ("enforce_gtid_consistency", "OFF", 1, None, None, "enum"),
    ("read_only", "OFF", 1, None, None, "bool"), ("super_read_only", "OFF", 1, None, None, "bool"),
    ("sql_mode", "ONLY_FULL_GROUP_BY,STRICT_TRANS_TABLES,NO_ZERO_IN_DATE,NO_ZERO_DATE,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION", 1, None, None, "str"),
    ("character_set_server", "utf8mb4", 1, None, None, "str"), ("collation_server", "utf8mb4_0900_ai_ci", 1, None, None, "str"),
    ("transaction_isolation", "REPEATABLE-READ", 1, None, None, "str"), ("autocommit", "ON", 1, None, None, "bool"),
    ("skip_name_resolve", "OFF", 0, None, None, "bool"), ("bind_address", "127.0.0.1", 0, None, None, "str"), ("port", "3306", 0, None, None, "int"),
    ("table_open_cache", "4000", 1, 1, 524288, "int"), ("thread_cache_size", "9", 1, 0, 16384, "int"), ("version", MYSQL_VERSION, 0, None, None, "str"),
    ("local_infile", "OFF", 1, None, None, "bool"), ("validate_password.policy", "MEDIUM", 1, None, None, "str"),
    ("default_password_lifetime", "0", 1, 0, 65535, "int"), ("replica_parallel_workers", "4", 1, 0, 1024, "int"),
    ("sql_replica_skip_counter", "0", 1, 0, 4294967295, "int"), ("relay_log_recovery", "OFF", 0, None, None, "bool"),
    ("lower_case_table_names", "0", 0, 0, 2, "int"), ("event_scheduler", "ON", 1, None, None, "enum"),
]

_MYSQL_STATUS = [("Threads_connected", "1"), ("Threads_running", "1"), ("Max_used_connections", "1"), ("Connections", "1"), ("Aborted_connects", "0"),
                 ("Slow_queries", "0"), ("Created_tmp_tables", "0"), ("Created_tmp_disk_tables", "0"), ("Innodb_buffer_pool_reads", "0"),
                 ("Innodb_buffer_pool_read_requests", "0"), ("Innodb_row_lock_waits", "0"), ("Innodb_deadlocks", "0"), ("Select_full_join", "0"),
                 ("Uptime", "3600"), ("Questions", "1")]

_PG_DDL = """
CREATE TABLE pg_catalog.pg_settings (name TEXT PRIMARY KEY, setting TEXT, unit TEXT, category TEXT, context TEXT, vartype TEXT, min_val TEXT, max_val TEXT, boot_val TEXT, reset_val TEXT, source TEXT DEFAULT 'default', pending_restart INTEGER DEFAULT 0);
CREATE TABLE pg_catalog.pg_stat_activity (datid INTEGER, datname TEXT, pid INTEGER PRIMARY KEY, usename TEXT, application_name TEXT, client_addr TEXT, backend_start TEXT, xact_start TEXT, query_start TEXT, state_change TEXT, wait_event_type TEXT, wait_event TEXT, state TEXT, backend_xid INTEGER, backend_xmin INTEGER, query TEXT, backend_type TEXT DEFAULT 'client backend');
CREATE TABLE pg_catalog.pg_locks (locktype TEXT, database INTEGER, relation TEXT, page INTEGER, tuple INTEGER, transactionid INTEGER, pid INTEGER, mode TEXT, granted INTEGER);
CREATE TABLE pg_catalog.pg_roles (oid INTEGER PRIMARY KEY AUTOINCREMENT, rolname TEXT UNIQUE, rolsuper INTEGER DEFAULT 0, rolinherit INTEGER DEFAULT 1, rolcreaterole INTEGER DEFAULT 0, rolcreatedb INTEGER DEFAULT 0, rolcanlogin INTEGER DEFAULT 0, rolreplication INTEGER DEFAULT 0, rolconnlimit INTEGER DEFAULT -1, rolvaliduntil TEXT);
CREATE TABLE pg_catalog.pg_auth_members (roleid TEXT, member TEXT, grantor TEXT, admin_option INTEGER DEFAULT 0);
CREATE TABLE pg_catalog.pg_stat_user_tables (relid INTEGER, schemaname TEXT DEFAULT 'public', relname TEXT PRIMARY KEY, seq_scan INTEGER DEFAULT 0, idx_scan INTEGER DEFAULT 0, n_tup_ins INTEGER DEFAULT 0, n_tup_upd INTEGER DEFAULT 0, n_tup_del INTEGER DEFAULT 0, n_live_tup INTEGER DEFAULT 0, n_dead_tup INTEGER DEFAULT 0, last_vacuum TEXT, last_autovacuum TEXT, last_analyze TEXT, last_autoanalyze TEXT, vacuum_count INTEGER DEFAULT 0, autovacuum_count INTEGER DEFAULT 0, analyze_count INTEGER DEFAULT 0);
CREATE TABLE pg_catalog.pg_stat_statements (queryid INTEGER, query TEXT, calls INTEGER, total_exec_time REAL, mean_exec_time REAL, rows INTEGER, shared_blks_hit INTEGER, shared_blks_read INTEGER, temp_blks_written INTEGER);
CREATE TABLE pg_catalog.pg_replication_slots (slot_name TEXT PRIMARY KEY, plugin TEXT, slot_type TEXT DEFAULT 'physical', database TEXT, active INTEGER DEFAULT 0, active_pid INTEGER, restart_lsn TEXT, confirmed_flush_lsn TEXT, wal_status TEXT DEFAULT 'reserved', safe_wal_size INTEGER);
CREATE TABLE pg_catalog.pg_stat_replication (pid INTEGER, usename TEXT, application_name TEXT, client_addr TEXT, state TEXT, sent_lsn TEXT, write_lsn TEXT, flush_lsn TEXT, replay_lsn TEXT, sync_state TEXT);
CREATE TABLE pg_catalog.pg_stat_archiver (archived_count INTEGER DEFAULT 0, last_archived_wal TEXT, last_archived_time TEXT, failed_count INTEGER DEFAULT 0, last_failed_wal TEXT, last_failed_time TEXT);
CREATE TABLE pg_catalog.pg_stat_database (datname TEXT, numbackends INTEGER, xact_commit INTEGER, xact_rollback INTEGER, blks_read INTEGER, blks_hit INTEGER, deadlocks INTEGER DEFAULT 0, temp_files INTEGER DEFAULT 0, temp_bytes INTEGER DEFAULT 0);
CREATE TABLE pg_catalog.pg_hba_file_rules (line_number INTEGER PRIMARY KEY, type TEXT, database TEXT, user_name TEXT, address TEXT, auth_method TEXT, options TEXT, error TEXT);
CREATE TABLE pg_catalog.pg_class (relname TEXT PRIMARY KEY, relkind TEXT DEFAULT 'r', reltuples REAL DEFAULT -1, relpages INTEGER DEFAULT 0, relowner TEXT DEFAULT 'postgres');
CREATE TABLE pg_catalog.pg_extension (extname TEXT PRIMARY KEY, extversion TEXT);
CREATE TABLE pg_catalog.pg_available_extensions (name TEXT PRIMARY KEY, default_version TEXT, installed_version TEXT, comment TEXT);
CREATE TABLE pg_catalog.pg_tables (schemaname TEXT, tablename TEXT, tableowner TEXT, hasindexes INTEGER);
CREATE TABLE pg_catalog.pg_indexes (schemaname TEXT, tablename TEXT, indexname TEXT, indexdef TEXT);
CREATE TABLE information_schema.tables (table_catalog TEXT, table_schema TEXT, table_name TEXT, table_type TEXT);
CREATE TABLE information_schema.columns (table_schema TEXT, table_name TEXT, column_name TEXT, ordinal_position INTEGER, column_default TEXT, is_nullable TEXT, data_type TEXT);
CREATE TABLE information_schema.role_table_grants (grantor TEXT, grantee TEXT, table_schema TEXT DEFAULT 'public', table_name TEXT, privilege_type TEXT, is_grantable TEXT DEFAULT 'NO');
CREATE TABLE __lab.schema_acl (schema_name TEXT, grantee TEXT, privilege TEXT);
CREATE TABLE __lab.default_acl (owner TEXT, grantee TEXT, privilege TEXT);
CREATE TABLE __lab.table_owner (table_name TEXT PRIMARY KEY, owner TEXT);
CREATE TABLE __lab.dead_xid (relname TEXT PRIMARY KEY, dead_xid INTEGER);
CREATE TABLE __lab.server_state (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE __lab.pending_conf (name TEXT PRIMARY KEY, value TEXT);
CREATE TABLE __lab.notices (msg TEXT);
CREATE TABLE pg_catalog.pg_index (indexname TEXT, tablename TEXT, indisvalid INTEGER DEFAULT 1, indisunique INTEGER DEFAULT 0);
CREATE TABLE __lab.invalid_idx (name TEXT);
CREATE TABLE __lab.role_settings (role TEXT, name TEXT, value TEXT);
"""

# (name, setting, unit, context, vartype, min, max)
_PG_SETTINGS = [
    ("max_connections", "100", None, "postmaster", "integer", "1", "262143"), ("superuser_reserved_connections", "3", None, "postmaster", "integer", "0", "262143"),
    ("shared_buffers", "16384", "8kB", "postmaster", "integer", "16", "1073741823"), ("work_mem", "4096", "kB", "user", "integer", "64", "2147483647"),
    ("maintenance_work_mem", "65536", "kB", "user", "integer", "1024", "2147483647"), ("effective_cache_size", "524288", "8kB", "user", "integer", "1", "2147483647"),
    ("random_page_cost", "4", None, "user", "real", "0", "1.79769e+308"), ("default_statistics_target", "100", None, "user", "integer", "1", "10000"),
    ("wal_level", "replica", None, "postmaster", "enum", None, None), ("max_wal_senders", "10", None, "postmaster", "integer", "0", "262143"),
    ("max_replication_slots", "10", None, "postmaster", "integer", "0", "262143"), ("max_slot_wal_keep_size", "-1", "MB", "sighup", "integer", "-1", "2147483647"),
    ("wal_keep_size", "0", "MB", "sighup", "integer", "0", "2147483647"), ("max_wal_size", "1024", "MB", "sighup", "integer", "2", "2147483647"),
    ("checkpoint_timeout", "300", "s", "sighup", "integer", "30", "86400"), ("checkpoint_completion_target", "0.9", None, "sighup", "real", "0", "1"),
    ("archive_mode", "off", None, "postmaster", "enum", None, None), ("archive_command", "(disabled)", None, "sighup", "string", None, None),
    ("fsync", "on", None, "sighup", "bool", None, None), ("synchronous_commit", "on", None, "user", "enum", None, None),
    ("autovacuum", "on", None, "sighup", "bool", None, None), ("autovacuum_vacuum_scale_factor", "0.2", None, "sighup", "real", "0", "100"),
    ("autovacuum_vacuum_threshold", "50", None, "sighup", "integer", "0", "2147483647"), ("autovacuum_naptime", "60", "s", "sighup", "integer", "1", "2147483"),
    ("autovacuum_max_workers", "3", None, "postmaster", "integer", "1", "262143"), ("autovacuum_vacuum_cost_limit", "-1", None, "sighup", "integer", "-1", "10000"),
    ("statement_timeout", "0", "ms", "user", "integer", "0", "2147483647"), ("lock_timeout", "0", "ms", "user", "integer", "0", "2147483647"),
    ("idle_in_transaction_session_timeout", "0", "ms", "user", "integer", "0", "2147483647"), ("deadlock_timeout", "1000", "ms", "superuser", "integer", "1", "2147483647"),
    ("log_min_duration_statement", "-1", "ms", "superuser", "integer", "-1", "2147483647"), ("log_lock_waits", "off", None, "superuser", "bool", None, None),
    ("log_connections", "off", None, "superuser-backend", "bool", None, None), ("ssl", "off", None, "sighup", "bool", None, None),
    ("listen_addresses", "localhost", None, "postmaster", "string", None, None), ("port", "5432", None, "postmaster", "integer", "1", "65535"),
    ("hot_standby", "on", None, "postmaster", "bool", None, None), ("password_encryption", "scram-sha-256", None, "user", "enum", None, None),
    ("shared_preload_libraries", "", None, "postmaster", "string", None, None), ("temp_file_limit", "-1", "kB", "superuser", "integer", "-1", "2147483647"),
    ("jit", "on", None, "user", "bool", None, None), ("search_path", '"$user", public', None, "user", "string", None, None),
    ("default_transaction_isolation", "read committed", None, "user", "enum", None, None), ("timezone", "UTC", None, "user", "string", None, None),
    ("server_version", "16.2", None, "internal", "string", None, None), ("max_locks_per_transaction", "64", None, "postmaster", "integer", "10", "2147483647"),
    ("wal_compression", "off", None, "superuser", "enum", None, None), ("track_io_timing", "off", None, "superuser", "bool", None, None),
]

_PG_EXTENSIONS = [("plpgsql", "1.0", "PL/pgSQL procedural language"), ("pg_stat_statements", "1.10", "track planning and execution statistics"),
                  ("pgcrypto", "1.3", "cryptographic functions"), ("uuid-ossp", "1.1", "generate universally unique identifiers"),
                  ("pg_trgm", "1.6", "text similarity measurement and index searching based on trigrams"), ("hstore", "1.8", "data type for key/value pairs"),
                  ("btree_gin", "1.3", "support for indexing common datatypes in GIN"), ("citext", "1.6", "case-insensitive character string type")]


def _unit_bytes(unit, value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return int(v * {"8kB": 8192, "kB": 1024, "MB": 1024 ** 2, "GB": 1024 ** 3, None: 1}.get(unit, 1))


# ----------------------------------------------------------------------------------------------------------------------
# error translation
# ----------------------------------------------------------------------------------------------------------------------
def _near(text, token):
    if token:
        k = text.find(token)
        if k >= 0:
            return text[k:]
    return token or ""


def translate_error(dialect, exc, stmt_text):
    """Turn a sqlite3 error into the message the target server would print."""
    msg = str(exc)
    if isinstance(exc, SqlError):
        return exc.message
    if dialect == "sqlite" or not msg:
        return "%s: %s" % (type(exc).__name__, msg)
    line = stmt_text.count("\n") + 1
    m = re.match(r'near "(.*)": syntax error', msg)
    if m or msg.startswith("incomplete input"):
        tok = m.group(1) if m else ""
        if dialect == "mysql":
            near = _near(stmt_text, tok)
            return ("ERROR 1064 (42000): You have an error in your SQL syntax; check the manual that corresponds to your MySQL server "
                    "version for the right syntax to use near '%s' at line %d" % (near[:120], line))
        return 'ERROR:  syntax error at or near "%s"' % (tok if tok else "end of input")
    m = re.match(r"no such table: (?:main\.)?(\S+)", msg)
    if m:
        t = m.group(1)
        return ("ERROR 1146 (42S02): Table 'lab.%s' doesn't exist" % t) if dialect == "mysql" else 'ERROR:  relation "%s" does not exist' % t
    m = re.match(r"no such column: (?:\w+\.)?(\S+)", msg)
    if m:
        c = m.group(1)
        return ("ERROR 1054 (42S22): Unknown column '%s' in 'field list'" % c) if dialect == "mysql" else 'ERROR:  column "%s" does not exist' % c
    m = re.match(r"UNIQUE constraint failed: (\S+?)(?:, |$)", msg)
    if m:
        col = m.group(1)
        tbl = col.split(".")[0]
        return ("ERROR 1062 (23000): Duplicate entry for key '%s'" % col) if dialect == "mysql" else (
            'ERROR:  duplicate key value violates unique constraint "%s_%s_key"' % (tbl, col.split(".")[-1]))
    m = re.match(r"NOT NULL constraint failed: (\w+)\.(\w+)", msg)
    if m:
        return ("ERROR 1048 (23000): Column '%s' cannot be null" % m.group(2)) if dialect == "mysql" else (
            'ERROR:  null value in column "%s" of relation "%s" violates not-null constraint' % (m.group(2), m.group(1)))
    if "FOREIGN KEY constraint failed" in msg:
        return ("ERROR 1452 (23000): Cannot add or update a child row: a foreign key constraint fails" if dialect == "mysql" else
                'ERROR:  insert or update on table violates foreign key constraint')
    m = re.match(r"table (\S+) already exists", msg)
    if m:
        return ("ERROR 1050 (42S01): Table '%s' already exists" % m.group(1)) if dialect == "mysql" else 'ERROR:  relation "%s" already exists' % m.group(1)
    m = re.match(r"CHECK constraint failed: (\S+)", msg)
    if m:
        name = m.group(1)
        if name.startswith("__len_") and dialect == "mysql":
            return "ERROR 1406 (22001): Data too long for column '%s' at row 1" % name[len("__len_"):]
        return ("ERROR 3819 (HY000): Check constraint '%s' is violated." % name) if dialect == "mysql" else (
            'ERROR:  new row for relation violates check constraint "%s"' % name)
    if msg.startswith("ERROR ") or msg.startswith("ERROR:") or msg.startswith("FATAL:"):
        return msg
    m = re.match(r"(?:RAISE|ABORT): (.*)", msg)
    if m:
        return m.group(1)
    if "attempt to write a readonly" in msg or "not authorized" in msg:
        return ("ERROR 1142 (42000): command denied to user" if dialect == "mysql" else "ERROR:  permission denied")
    return ("ERROR 1105 (HY000): %s" % msg) if dialect == "mysql" else "ERROR:  %s" % msg


# ----------------------------------------------------------------------------------------------------------------------
# the engine
# ----------------------------------------------------------------------------------------------------------------------
def _plan_rows(con, sql):
    return [tuple(r) for r in con.execute("EXPLAIN QUERY PLAN " + sql)]


def _first_word(sql, n=1):
    return re.sub(r"\s+", " ", sql.strip()).upper().split(" ")[:n]


class Engine(object):
    """One simulated server session over a sqlite3 connection (`con` must be in autocommit mode: isolation_level=None)."""

    def __init__(self, con, dialect="sqlite", files=None, files0=None):
        self.con = con
        self.files = dict(files or {})
        self.files0 = dict(files0 if files0 is not None else (files or {}))
        self.down = None
        self._in_fn = 0
        self.history = []
        self._allowed = None
        self.locked = False
        self.log = []
        self.hba_active = []
        self.dialect = dialect if dialect in ("mysql", "postgresql") else "sqlite"
        self.user_vars = {}
        self.session_vars = {}
        self.role = None
        self.vertical = False
        self.xact = False
        self.notices = []
        self.last_insert_id = 0
        self._pending_error = None
        self.pid = 4242
        if self.dialect == "sqlite":
            return
        schemas = _MYSQL_SCHEMAS if self.dialect == "mysql" else _PG_SCHEMAS
        for s in schemas:
            con.execute("ATTACH DATABASE ':memory:' AS %s" % s)
        con.executescript(_MYSQL_DDL if self.dialect == "mysql" else _PG_DDL)
        self._register_functions()
        if self.dialect == "mysql":
            con.executemany("INSERT INTO performance_schema.global_variables VALUES (?,?)", [(n, v) for n, v, d, a, b, k in _MYSQL_VARS])
            con.executemany("INSERT INTO __lab.var_meta VALUES (?,?,?,?,?)", [(n, d, None if a is None else float(a), None if b is None else float(b), k) for n, v, d, a, b, k in _MYSQL_VARS])
            con.executemany("INSERT INTO performance_schema.global_status VALUES (?,?)", _MYSQL_STATUS)
            con.execute("INSERT INTO information_schema.processlist VALUES (1, 'root', 'localhost', NULL, 'Query', 0, 'executing', 'SHOW PROCESSLIST')")
            con.execute("INSERT INTO mysql.user (Host, User) VALUES ('localhost','root')")
            con.execute("INSERT INTO mysql.privs VALUES ('root','localhost','global',NULL,NULL,'ALL PRIVILEGES',1)")
            con.execute("INSERT INTO __lab.server_state VALUES ('ram_bytes', ?)", (str(4 * 1024 ** 3),))
        else:
            con.executemany("INSERT INTO pg_catalog.pg_settings (name,setting,unit,context,vartype,min_val,max_val,boot_val,reset_val) VALUES (?,?,?,?,?,?,?,?,?)",
                            [(n, v, u, c, t, a, b, v, v) for n, v, u, c, t, a, b in _PG_SETTINGS])
            con.execute("INSERT INTO pg_catalog.pg_roles (rolname, rolsuper, rolcanlogin, rolcreaterole, rolcreatedb, rolreplication) VALUES ('postgres',1,1,1,1,1)")
            con.execute("INSERT INTO pg_catalog.pg_stat_activity (datname, pid, usename, application_name, state, query, backend_xmin) VALUES "
                        "('lab', 4242, 'postgres', 'psql', 'active', 'SELECT * FROM pg_stat_activity', NULL)")
            con.executemany("INSERT INTO pg_catalog.pg_available_extensions VALUES (?,?,NULL,?)", _PG_EXTENSIONS)
            con.execute("INSERT INTO pg_catalog.pg_extension VALUES ('plpgsql','1.0')")
            con.execute("INSERT INTO pg_catalog.pg_stat_archiver (archived_count, failed_count) VALUES (0, 0)")
            con.executemany("INSERT INTO __lab.server_state VALUES (?,?)", [("in_recovery", "f"), ("current_lsn", "0/3000000"), ("wal_bytes", "0"), ("restart_count", "0"), ("ram_bytes", str(4 * 1024 ** 3))])
            for k, v in self.files0.items():
                if k.rsplit("/", 1)[-1] == "pg_hba.conf":
                    self.hba_active = [r for r in self.parse_hba(v) if not r[7]]
            if not self.hba_active:
                self.hba_active = [r for r in self.parse_hba("local all all peer\nhost all all 127.0.0.1/32 scram-sha-256\nhost all all ::1/128 scram-sha-256\n") if not r[7]]
        if self.dialect == "mysql":
            con.execute("INSERT INTO __lab.server_state VALUES ('ram_bytes', ?)", (str(4 * 1024 ** 3),)) if False else None

    # -- functions ------------------------------------------------------------------------------------------------------
    def _fn(self, name, nargs, func, deterministic=False):
        def wrapped(*a):
            self._in_fn += 1
            try:
                return func(*a)
            except SqlError as e:
                self._pending_error = e
                raise
            finally:
                self._in_fn -= 1
        self.con.create_function(name, nargs, wrapped)

    def _register_functions(self):
        import datetime
        import hashlib
        import time as _t

        def to_dt(v):
            if v is None:
                return None
            if isinstance(v, (int, float)):
                return _utcfromts(v)
            s = str(v).strip().replace("T", " ")
            for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
                try:
                    return datetime.datetime.strptime(s[:19] if "%S" in f else s[:16] if "%H" in f else s[:10], f)
                except ValueError:
                    continue
            return None

        def concat(*a):
            return None if any(x is None for x in a) else "".join(str(x) for x in a)

        def concat_ws(sep, *a):
            return None if sep is None else str(sep).join(str(x) for x in a if x is not None)

        def left(s, n):
            return None if s is None else str(s)[:max(0, int(n))]

        def right(s, n):
            return None if s is None else (str(s)[-int(n):] if int(n) > 0 else "")

        def lpad(s, n, p):
            s = str(s)
            return s[:int(n)] if len(s) >= int(n) else (str(p) * int(n))[: int(n) - len(s)] + s

        def rpad(s, n, p):
            s = str(s)
            return s[:int(n)] if len(s) >= int(n) else s + (str(p) * int(n))[: int(n) - len(s)]

        def date_trunc(unit, ts):
            d = to_dt(ts)
            if d is None:
                return None
            u = str(unit).lower()
            if u == "year":
                d = d.replace(month=1, day=1, hour=0, minute=0, second=0)
            elif u == "month":
                d = d.replace(day=1, hour=0, minute=0, second=0)
            elif u == "day":
                d = d.replace(hour=0, minute=0, second=0)
            elif u == "hour":
                d = d.replace(minute=0, second=0)
            elif u == "minute":
                d = d.replace(second=0)
            return d.strftime("%Y-%m-%d %H:%M:%S")

        def extract(field, ts):
            d = to_dt(ts)
            if d is None:
                return None
            f = str(field).lower()
            return {"year": d.year, "month": d.month, "day": d.day, "hour": d.hour, "minute": d.minute, "second": d.second,
                    "dow": (d.weekday() + 1) % 7, "isodow": d.weekday() + 1, "doy": d.timetuple().tm_yday,
                    "epoch": int((d - datetime.datetime(1970, 1, 1)).total_seconds()), "week": d.isocalendar()[1], "quarter": (d.month - 1) // 3 + 1}.get(f)

        def date_format(ts, fmt):
            d = to_dt(ts)
            if d is None:
                return None
            m = {"Y": "%Y", "y": "%y", "m": "%m", "d": "%d", "H": "%H", "i": "%M", "s": "%S", "S": "%S", "M": "%B", "b": "%b", "W": "%A", "a": "%a", "j": "%j", "e": "%d", "%": "%%"}
            out, i, f = [], 0, str(fmt)
            while i < len(f):
                if f[i] == "%" and i + 1 < len(f):
                    out.append(d.strftime(m[f[i + 1]]) if f[i + 1] in m else f[i + 1]); i += 2
                else:
                    out.append(f[i]); i += 1
            return "".join(out)

        def datediff(a, b):
            x, y = to_dt(a), to_dt(b)
            return None if x is None or y is None else (x.replace(hour=0, minute=0, second=0) - y.replace(hour=0, minute=0, second=0)).days

        def now():
            return _utcnow().strftime("%Y-%m-%d %H:%M:%S")

        def greatest(*a):
            a = [x for x in a if x is not None]
            return max(a) if a else None

        def least(*a):
            a = [x for x in a if x is not None]
            return min(a) if a else None

        def substring_index(s, d, n):
            parts = str(s).split(str(d))
            n = int(n)
            return str(d).join(parts[:n]) if n >= 0 else str(d).join(parts[n:])

        def regexp(pat, s):
            return None if s is None else 1 if re.search(str(pat), str(s)) else 0

        f = self._fn
        f("regexp", 2, regexp)
        f("greatest", -1, greatest)
        f("least", -1, least)
        f("now", 0, now)
        f("concat", -1, concat)
        f("concat_ws", -1, concat_ws)
        f("left", 2, left)
        f("right", 2, right)
        f("lpad", 3, lpad)
        f("rpad", 3, rpad)
        f("md5", 1, lambda s: hashlib.md5(str(s).encode()).hexdigest())
        f("repeat", 2, lambda s, n: str(s) * int(n))
        f("reverse", 1, lambda s: str(s)[::-1])
        f("split_part", 3, lambda s, d, n: (str(s).split(str(d)) + [""] * 99)[int(n) - 1] if int(n) > 0 else "")
        f("char_length", 1, lambda s: None if s is None else len(str(s)))
        f("__mb4_ok", 1, lambda s: 1 if s is None or all(ord(c) <= 0xFFFF for c in str(s)) else 0)
        if self.dialect == "mysql":
            f("if", 3, lambda c, a, b: a if c else b)
            f("curdate", 0, lambda: now()[:10])
            f("date_format", 2, date_format)
            f("datediff", 2, datediff)
            f("unix_timestamp", -1, lambda *a: int(_t.time()) if not a else extract("epoch", a[0]))
            f("from_unixtime", 1, lambda n: _utcfromts(float(n)).strftime("%Y-%m-%d %H:%M:%S"))
            f("substring_index", 3, substring_index)
            f("sleep", 1, lambda n: 0)
            f("pow", 2, lambda a, b: float(a) ** float(b))
            f("rand", -1, lambda *a: 0.5)
            f("database", 0, lambda: "lab")
            f("user", 0, lambda: "root@localhost")
            f("current_user", 0, lambda: "root@localhost")
            f("version", 0, lambda: MYSQL_VERSION)
            f("connection_id", 0, lambda: 1)
            f("last_insert_id", 0, lambda: self.last_insert_id)
            f("truncate", 2, lambda x, d: int(float(x) * 10 ** int(d)) / 10 ** int(d))
            f("field", -1, lambda v, *a: (list(map(str, a)).index(str(v)) + 1) if str(v) in list(map(str, a)) else 0)
            f("locate", 2, lambda sub, s: str(s).find(str(sub)) + 1)
            f("year", 1, lambda d: extract("year", d))
            f("month", 1, lambda d: extract("month", d))
            f("day", 1, lambda d: extract("day", d))
            f("hour", 1, lambda d: extract("hour", d))
            f("dayofweek", 1, lambda d: extract("dow", d) + 1)
            f("weekday", 1, lambda d: extract("isodow", d) - 1)
            f("date", 1, lambda d: None if to_dt(d) is None else to_dt(d).strftime("%Y-%m-%d"))
        else:
            f("date_trunc", 2, date_trunc)
            f("__extract", 2, extract)
            f("current_database", 0, lambda: "lab")
            f("version", 0, lambda: PG_VERSION)
            f("pg_backend_pid", 0, lambda: self.pid)
            f("pg_sleep", 1, lambda n: None)
            f("random", 0, lambda: 0.5)
            f("gen_random_uuid", 0, lambda: "00000000-0000-4000-8000-000000000000")
            f("pg_is_in_recovery", 0, lambda: self._state("in_recovery") in ("t", "true", "1"))
            f("pg_current_wal_lsn", 0, lambda: self._state("current_lsn") or "0/0")
            f("pg_wal_lsn_diff", 2, lambda a, b: self._lsn(a) - self._lsn(b))
            f("pg_size_pretty", 1, self._size_pretty)
            f("__age", 1, lambda x: None if to_dt(x) is None else (_utcnow() - to_dt(x)).total_seconds())
            f("pg_promote", -1, self._promote)
            f("pg_wal_replay_pause", 0, lambda: self._replay(True))
            f("pg_wal_replay_resume", 0, lambda: self._replay(False))
            f("pg_is_wal_replay_paused", 0, lambda: 1 if self._state("replay_paused") in ("t", "true", "1") else 0)
            f("pg_last_wal_receive_lsn", 0, lambda: self._state("receive_lsn"))
            f("pg_last_wal_replay_lsn", 0, lambda: self._state("replay_lsn"))
            f("pg_create_logical_replication_slot", 2, self._create_logical_slot)
            f("current_setting", 1, self._current_setting)
            f("current_setting", 2, lambda n, m: self._current_setting(n, True))
            f("set_config", 3, self._set_config)
            f("pg_terminate_backend", 1, self._terminate)
            f("pg_cancel_backend", 1, self._cancel)
            f("pg_blocking_pids", 1, self._blocking)
            f("pg_reload_conf", 0, self._pg_reload)
            f("pg_create_physical_replication_slot", 1, self._create_slot)
            f("pg_drop_replication_slot", 1, self._drop_slot)
            f("pg_switch_wal", 0, self._switch_wal)
            f("txid_current", 0, lambda: 1000)
            f("pg_table_size", 1, lambda t: self._count_rows(t) * 100)
            f("age", 1, lambda x: x)

    # -- small state helpers --------------------------------------------------------------------------------------------
    def _state(self, k):
        r = self.con.execute("SELECT v FROM __lab.server_state WHERE k=?", (k,)).fetchone()
        return r[0] if r else None

    def _set_state(self, k, v):
        self.con.execute("INSERT OR REPLACE INTO __lab.server_state VALUES (?,?)", (k, str(v)))

    def _lsn(self, s):
        try:
            hi, lo = str(s).split("/")
            return (int(hi, 16) << 32) + int(lo, 16)
        except ValueError:
            return 0

    def _size_pretty(self, n):
        n = float(n)
        for unit, div in (("bytes", 1), ("kB", 1024), ("MB", 1024 ** 2), ("GB", 1024 ** 3), ("TB", 1024 ** 4)):
            if abs(n) < div * 1024 or unit == "TB":
                return ("%d %s" % (n / div, unit)) if unit == "bytes" else ("%d %s" % (round(n / div), unit))

    def _count_rows(self, t):
        try:
            return self.con.execute('SELECT COUNT(*) FROM main."%s"' % str(t).replace('"', "")).fetchone()[0]
        except sqlite3.Error:
            return 0

    def _warn(self, level, code, msg):
        self.con.execute("INSERT INTO __lab.warnings VALUES (?,?,?)", (level, code, msg))

    def _note(self, msg):
        self.notices.append(msg)

    # -- MySQL: KILL ----------------------------------------------------------------------------------------------------
    def _kill_fn(self, tid):
        return self._kill(int(tid), "CONNECTION")

    def _kill(self, tid, kind):
        r = self.con.execute("SELECT ID, USER FROM information_schema.processlist WHERE ID=?", (tid,)).fetchone()
        if not r:
            raise SqlError("ERROR 1094 (HY000): Unknown thread id: %d" % tid, 1094)
        if tid == 1:
            raise SqlError("ERROR 1317 (70100): Query execution was interrupted", 1317)
        if kind == "QUERY":
            self.con.execute("UPDATE information_schema.processlist SET COMMAND='Sleep', STATE='', INFO=NULL, TIME=0 WHERE ID=?", (tid,))
        else:
            self.con.execute("DELETE FROM information_schema.processlist WHERE ID=?", (tid,))
        return 0

    # -- PostgreSQL: backends, settings ---------------------------------------------------------------------------------
    def _role_is_super(self):
        if self.role is None:
            return True
        r = self.con.execute("SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname=?", (self.role,)).fetchone()
        return bool(r and r[0])

    def _terminate(self, pid):
        r = self.con.execute("SELECT usename FROM pg_catalog.pg_stat_activity WHERE pid=?", (pid,)).fetchone()
        if not r:
            self._note("WARNING:  PID %s is not a PostgreSQL backend process" % pid)
            return 0
        if pid == self.pid:
            raise SqlError("FATAL:  terminating connection due to administrator command", 0)
        if not self._role_is_super() and r[0] != self.role:
            raise SqlError("ERROR:  permission denied to terminate process\nDETAIL:  Only roles with the SUPERUSER attribute may terminate processes of roles with the SUPERUSER attribute." if False else
                           "ERROR:  must be a superuser to terminate superuser process" if self._is_super_name(r[0]) else
                           "ERROR:  permission denied to terminate process\nDETAIL:  Only roles with privileges of the role whose process is being terminated or with privileges of the \"pg_signal_backend\" role may terminate this process.")
        self.con.execute("DELETE FROM pg_catalog.pg_locks WHERE pid=?", (pid,))
        self.con.execute("DELETE FROM pg_catalog.pg_stat_activity WHERE pid=?", (pid,))
        return 1

    def _is_super_name(self, name):
        r = self.con.execute("SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname=?", (name,)).fetchone()
        return bool(r and r[0])

    def _cancel(self, pid):
        r = self.con.execute("SELECT usename, state FROM pg_catalog.pg_stat_activity WHERE pid=?", (pid,)).fetchone()
        if not r:
            self._note("WARNING:  PID %s is not a PostgreSQL backend process" % pid)
            return 0
        if not self._role_is_super() and r[0] != self.role:
            raise SqlError("ERROR:  permission denied to cancel query\nDETAIL:  Only roles with privileges of the role whose query is being canceled or with privileges of the \"pg_signal_backend\" role may cancel this query.")
        if r[1] == "idle in transaction":
            return 1  # cancelling an idle-in-transaction backend does nothing: there is no running query
        self.con.execute("UPDATE pg_catalog.pg_stat_activity SET state='idle', wait_event_type=NULL, wait_event=NULL WHERE pid=?", (pid,))
        self.con.execute("DELETE FROM pg_catalog.pg_locks WHERE pid=? AND granted=0", (pid,))
        return 1

    _LOCK_MODES = ["AccessShareLock", "RowShareLock", "RowExclusiveLock", "ShareUpdateExclusiveLock", "ShareLock", "ShareRowExclusiveLock", "ExclusiveLock", "AccessExclusiveLock"]
    _LOCK_CONFLICTS = {1: {8}, 2: {7, 8}, 3: {5, 6, 7, 8}, 4: {4, 5, 6, 7, 8}, 5: {3, 4, 6, 7, 8}, 6: {3, 4, 5, 6, 7, 8}, 7: {2, 3, 4, 5, 6, 7, 8}, 8: {1, 2, 3, 4, 5, 6, 7, 8}}

    def _lock_level(self, mode):
        try:
            return self._LOCK_MODES.index(mode) + 1
        except ValueError:
            return 1

    def _blocking(self, pid):
        """pg_blocking_pids: holders of conflicting granted locks, plus earlier waiters in the queue whose requested mode conflicts."""
        locks = self.con.execute("SELECT rowid, pid, locktype, COALESCE(relation,''), COALESCE(transactionid,0), mode, granted FROM pg_catalog.pg_locks ORDER BY rowid").fetchall()
        mine = [l for l in locks if l[1] == pid and not l[6]]
        out = set()
        for w in mine:
            wl = self._lock_level(w[5])
            for o in locks:
                if o[1] == pid or (o[2], o[3], o[4]) != (w[2], w[3], w[4]):
                    continue
                if self._lock_level(o[5]) in self._LOCK_CONFLICTS[wl] and (o[6] or o[0] < w[0]):
                    out.add(o[1])
        return "{" + ",".join(str(x) for x in sorted(out)) + "}"

    def _setting_row(self, name):
        r = self.con.execute("SELECT name, setting, unit, context, vartype, min_val, max_val FROM pg_catalog.pg_settings WHERE name=?", (name.lower(),)).fetchone()
        if not r:
            raise SqlError('ERROR:  unrecognized configuration parameter "%s"' % name)
        return r

    def _pg_show_value(self, name):
        n, setting, unit, ctx, vt, lo, hi = self._setting_row(name)
        if name.lower() in self.session_vars:
            setting = self.session_vars[name.lower()]
        if unit == "8kB":
            b = int(float(setting)) * 8192
            for u, d in (("GB", 1024 ** 3), ("MB", 1024 ** 2), ("kB", 1024)):
                if b % d == 0 and b >= d:
                    return "%d%s" % (b // d, u)
            return "%dB" % b
        if unit == "kB":
            b = int(float(setting)) * 1024
            for u, d in (("GB", 1024 ** 3), ("MB", 1024 ** 2), ("kB", 1024)):
                if b % d == 0 and b >= d:
                    return "%d%s" % (b // d, u)
        if unit in ("ms", "s", "MB"):
            return "%s%s" % (setting, unit) if setting not in ("0", "-1") else setting
        return setting

    def _current_setting(self, name, missing_ok=False):
        try:
            return self._pg_show_value(str(name))
        except SqlError:
            if missing_ok:
                return None
            raise SqlError('ERROR:  unrecognized configuration parameter "%s"' % name)

    def _set_config(self, name, value, is_local):
        self._set_pg(str(name), "'%s'" % value)
        return self._pg_show_value(str(name))

    def _normalise_pg_value(self, name, raw):
        n, setting, unit, ctx, vt, lo, hi = self._setting_row(name)
        v = str(raw).strip().strip("'")
        if vt == "bool":
            lv = v.lower()
            if lv in ("on", "true", "yes", "1", "t"):
                return "on"
            if lv in ("off", "false", "no", "0", "f"):
                return "off"
            raise SqlError('ERROR:  parameter "%s" requires a Boolean value' % n)
        if vt in ("integer", "real"):
            m = re.match(r"^(-?\d+(?:\.\d+)?)\s*([a-zA-Z]*)$", v)
            if not m:
                raise SqlError('ERROR:  invalid value for parameter "%s": "%s"' % (n, v))
            num, suffix = float(m.group(1)), m.group(2)
            if unit in ("8kB", "kB", "MB") and suffix:
                byt = {"B": 1, "kB": 1024, "MB": 1024 ** 2, "GB": 1024 ** 3, "TB": 1024 ** 4}.get(suffix)
                if byt is None:
                    raise SqlError('ERROR:  invalid value for parameter "%s": "%s"\nHINT:  Valid units for this parameter are "B", "kB", "MB", "GB", and "TB".' % (n, v))
                per = {"8kB": 8192, "kB": 1024, "MB": 1024 ** 2}[unit]
                num = num * byt / per
            elif unit in ("ms", "s") and suffix:
                secs = {"us": 1e-6, "ms": 1e-3, "s": 1, "min": 60, "h": 3600, "d": 86400}.get(suffix)
                if secs is None:
                    raise SqlError('ERROR:  invalid value for parameter "%s": "%s"\nHINT:  Valid units for this parameter are "us", "ms", "s", "min", "h", and "d".' % (n, v))
                num = num * secs / (1e-3 if unit == "ms" else 1)
            elif unit == "8kB" and not suffix:
                num = num  # a bare number is in units of 8kB
            if lo is not None and num < float(lo) or hi is not None and num > float(hi):
                raise SqlError('ERROR:  %s is outside the valid range for parameter "%s" (%s .. %s)' % (v, n, lo, hi))
            return str(int(num)) if vt == "integer" else repr(num)
        return v

    def _set_pg(self, name, raw, persist=False, reload_now=False):
        n, setting, unit, ctx, vt, lo, hi = self._setting_row(name)
        val = self._normalise_pg_value(n, raw)
        if persist:
            self.con.execute("INSERT OR REPLACE INTO __lab.pending_conf VALUES (?,?)", (n, val))
            return
        if ctx in ("postmaster", "internal"):
            raise SqlError('ERROR:  parameter "%s" cannot be changed without restarting the server' % n if ctx == "postmaster" else 'ERROR:  parameter "%s" cannot be changed' % n)
        if ctx == "sighup":
            raise SqlError('ERROR:  parameter "%s" cannot be changed now' % n)
        if ctx == "superuser" and not self._role_is_super():
            raise SqlError('ERROR:  permission denied to set parameter "%s"' % n)
        self.session_vars[n] = val

    def _promote(self, *a):
        if self._state("in_recovery") not in ("t", "true", "1"):
            raise SqlError("ERROR:  recovery is not in progress\nHINT:  Recovery control functions can only be executed during recovery.")
        if self._state("replay_paused") in ("t", "true", "1"):
            self._note("WARNING:  server did not promote within 60 seconds")
            return 0
        self._set_state("in_recovery", "f")
        self._set_state("replay_lsn", self._state("receive_lsn") or self._state("replay_lsn"))
        self._log("LOG:  selected new timeline ID: 2")
        self._log("LOG:  database system is ready to accept connections")
        return 1

    def _replay(self, pause):
        if self._state("in_recovery") not in ("t", "true", "1"):
            raise SqlError("ERROR:  recovery is not in progress\nHINT:  Recovery control functions can only be executed during recovery.")
        self._set_state("replay_paused", "t" if pause else "f")
        if not pause:
            self._set_state("replay_lsn", self._state("receive_lsn") or self._state("replay_lsn"))
        return None

    def _create_logical_slot(self, name, plugin):
        lvl = self.con.execute("SELECT setting FROM pg_catalog.pg_settings WHERE name='wal_level'").fetchone()[0]
        if lvl != "logical":
            raise SqlError('ERROR:  logical decoding requires "wal_level" >= "logical"')
        mx = int(self.con.execute("SELECT setting FROM pg_catalog.pg_settings WHERE name='max_replication_slots'").fetchone()[0])
        n = self.con.execute("SELECT COUNT(*) FROM pg_catalog.pg_replication_slots").fetchone()[0]
        if n >= mx:
            raise SqlError("ERROR:  all replication slots are in use\nHINT:  Free one or increase \"max_replication_slots\".")
        if self.con.execute("SELECT 1 FROM pg_catalog.pg_replication_slots WHERE slot_name=?", (name,)).fetchone():
            raise SqlError('ERROR:  replication slot "%s" already exists' % name)
        self.con.execute("INSERT INTO pg_catalog.pg_replication_slots (slot_name, plugin, slot_type, database, restart_lsn, confirmed_flush_lsn) VALUES (?,?, 'logical', 'lab', ?, ?)",
                         (name, plugin, self._state("current_lsn"), self._state("current_lsn")))
        return name

    def _create_slot(self, name):
        if self.con.execute("SELECT 1 FROM pg_catalog.pg_replication_slots WHERE slot_name=?", (name,)).fetchone():
            raise SqlError('ERROR:  replication slot "%s" already exists' % name)
        self.con.execute("INSERT INTO pg_catalog.pg_replication_slots (slot_name, restart_lsn) VALUES (?, ?)", (name, self._state("current_lsn")))
        return name

    def _drop_slot(self, name):
        r = self.con.execute("SELECT active, active_pid FROM pg_catalog.pg_replication_slots WHERE slot_name=?", (name,)).fetchone()
        if not r:
            raise SqlError('ERROR:  replication slot "%s" does not exist' % name)
        if r[0]:
            raise SqlError('ERROR:  replication slot "%s" is active for PID %s' % (name, r[1]))
        self.con.execute("DELETE FROM pg_catalog.pg_replication_slots WHERE slot_name=?", (name,))
        return None

    def _switch_wal(self):
        lsn = self._lsn(self._state("current_lsn"))
        lsn += 16 * 1024 * 1024
        self._set_state("current_lsn", "%X/%X" % (lsn >> 32, lsn & 0xFFFFFFFF))
        return self._state("current_lsn")

    # -- execution entry point ------------------------------------------------------------------------------------------
    def execute(self, stmt):
        """Run one statement. Returns a result dict; raises SqlError (engine-style message) on failure."""
        if isinstance(stmt, str):
            stmt = Stmt(stmt)
        text = stmt.text
        self.notices = []
        self._pending_error = None
        self.history.append(text)
        try:
            m = re.match(r"(?is)^\s*LAB\s+(SERVER\s+DOWN|LOG\s+'((?:[^']|'')*)')\s*;?\s*$", text) if (self.dialect != "sqlite" and not self.locked) else None
            if m:
                # fixture-only directives: start the lab with the server down, and/or with lines already in the error log
                if m.group(2) is not None:
                    self._log(m.group(2).replace("''", "'"))
                else:
                    self.down = True
                res = {"changes": 0, "tag": None}
            elif self.dialect != "sqlite" and stmt.meta and re.match(r"(?is)^\\!|^system\s", text.strip()):
                res = self._shell(re.sub(r"(?is)^(\\!|system)\s*", "", text.strip()))
            elif self.dialect != "sqlite" and self.down and not (self.dialect == "postgresql" and stmt.meta and text.startswith("\\q")):
                raise SqlError(self._down_message())
            elif self.dialect == "sqlite":
                res = self._run_sqlite(text)
            elif self.dialect == "mysql":
                res = self._run_mysql(text, stmt)
            else:
                res = self._run_pg(text, stmt)
        except SqlError:
            raise
        except sqlite3.Error as exc:
            if self._pending_error is not None:
                raise self._pending_error
            raise SqlError(translate_error(self.dialect, exc, text))
        if self.notices:
            res["notices"] = list(self.notices)
        if stmt.vertical:
            res["vertical"] = True
        return res

    # -- generic sqlite pathway -----------------------------------------------------------------------------------------
    def _run_sqlite(self, text):
        cur = self.con.execute(text)
        return self._cursor_result(cur)

    def _cursor_result(self, cur, tag=None):
        if cur.description:
            rows = [list(r) for r in cur.fetchall()]
            return {"columns": [d[0] for d in cur.description], "rows": rows}
        return {"changes": max(cur.rowcount, 0), "tag": tag}

    def _result(self, columns, rows, **kw):
        out = {"columns": list(columns), "rows": [list(r) for r in rows]}
        out.update(kw)
        return out

    def _ok(self, changes=0, tag=None, message=None):
        out = {"changes": changes, "tag": tag}
        if message:
            out["message"] = message
        return out

    def refresh_catalog(self):
        """Rebuild information_schema.tables/columns/statistics and pg_tables/pg_indexes from the lab's real schema."""
        c = self.con
        objs = c.execute("SELECT type, name, tbl_name, sql FROM main.sqlite_master WHERE name NOT LIKE 'sqlite_%' AND type IN ('table','view','index')").fetchall()
        if self.dialect == "mysql":
            c.execute("DELETE FROM information_schema.tables"); c.execute("DELETE FROM information_schema.columns"); c.execute("DELETE FROM information_schema.statistics")
            for typ, name, tbl, sql in objs:
                if typ in ("table", "view"):
                    cnt = self._count_rows(name) if typ == "table" else None
                    c.execute("INSERT INTO information_schema.tables VALUES ('lab',?,?,?,?,?)", (name, "BASE TABLE" if typ == "table" else "VIEW", "InnoDB" if typ == "table" else None, cnt, "utf8mb4_0900_ai_ci"))
                    for i, col in enumerate(c.execute('PRAGMA main.table_info("%s")' % name).fetchall()):
                        key = "PRI" if col[5] else ""
                        c.execute("INSERT INTO information_schema.columns VALUES ('lab',?,?,?,?,?,?,?,?,?)", (name, col[1], i + 1, col[4], "NO" if col[3] or col[5] else "YES", (col[2] or "text").lower().split("(")[0], (col[2] or "text").lower(), key, "utf8mb4"))
                    for idx in c.execute('PRAGMA main.index_list("%s")' % name).fetchall():
                        for sq, ic in enumerate(c.execute('PRAGMA main.index_info("%s")' % idx[1]).fetchall()):
                            c.execute("INSERT INTO information_schema.statistics VALUES ('lab',?,?,?,?,?)", (name, 0 if idx[2] else 1, idx[1], sq + 1, ic[2]))
        else:
            for t in ("pg_catalog.pg_tables", "pg_catalog.pg_indexes", "information_schema.tables", "information_schema.columns", "pg_catalog.pg_index"):
                c.execute("DELETE FROM " + t)
            for typ, name, tbl, sql in objs:
                if typ in ("table", "view"):
                    owner = (c.execute("SELECT owner FROM __lab.table_owner WHERE table_name=?", (name,)).fetchone() or ["postgres"])[0]
                    has_idx = 1 if c.execute('PRAGMA main.index_list("%s")' % name).fetchall() else 0
                    if typ == "table":
                        c.execute("INSERT INTO pg_catalog.pg_tables VALUES ('public',?,?,?)", (name, owner, has_idx))
                    c.execute("INSERT INTO information_schema.tables VALUES ('lab','public',?,?)", (name, "BASE TABLE" if typ == "table" else "VIEW"))
                    for i, col in enumerate(c.execute('PRAGMA main.table_info("%s")' % name).fetchall()):
                        c.execute("INSERT INTO information_schema.columns VALUES ('public',?,?,?,?,?,?)", (name, col[1], i + 1, col[4], "NO" if col[3] or col[5] else "YES", (col[2] or "text").lower()))
                elif typ == "index" and sql:
                    c.execute("INSERT INTO pg_catalog.pg_indexes VALUES ('public',?,?,?)", (tbl, name, sql))
                    bad = c.execute("SELECT 1 FROM __lab.invalid_idx WHERE name=?", (name,)).fetchone()
                    c.execute("INSERT INTO pg_catalog.pg_index VALUES (?,?,?,?)", (name, tbl, 0 if bad else 1, 1 if re.match(r"(?i)\s*CREATE\s+UNIQUE", sql) else 0))

    # -- plans ----------------------------------------------------------------------------------------------------------
    def _explain(self, inner, analyze=False):
        try:
            plan = _plan_rows(self.con, inner)
        except sqlite3.Error as exc:
            raise SqlError(translate_error(self.dialect, exc, inner))
        if self.dialect == "mysql":
            rows = []
            for i, (nid, parent, notused, detail) in enumerate(plan):
                tbl, typ, key, extra = None, "ALL", None, []
                m = re.match(r"(SCAN|SEARCH) (?:TABLE )?(\S+)(?: AS \S+)?(?: USING (COVERING )?INDEX (\S+))?", detail)
                if m:
                    tbl, key = m.group(2), m.group(4)
                    if m.group(1) == "SEARCH":
                        typ = "range" if re.search(r"[<>]", detail) else "ref"
                        if "rowid=?" in detail or "PRIMARY KEY" in detail:
                            typ, key = "const", "PRIMARY"
                    elif key:
                        typ = "index"
                    if m.group(3):
                        extra.append("Using index")
                    elif typ == "ALL":
                        extra.append("Using where")
                elif "TEMP B-TREE" in detail:
                    if rows:
                        rows[-1][-1].append("Using temporary" if re.search(r"GROUP BY|DISTINCT", detail) else "Using filesort")
                    continue
                else:
                    continue
                rows.append([1, "SIMPLE", tbl, typ, key, key, None, None, extra])
            for r in rows:
                r[-1] = "; ".join(r[-1]) if r[-1] else None
            return self._result(["id", "select_type", "table", "type", "possible_keys", "key", "key_len", "ref", "rows", "filtered", "Extra"][:0] or
                                ["id", "select_type", "table", "type", "possible_keys", "key", "key_len", "ref", "Extra"], rows,
                                note="plan derived from SQLite's planner (stand-in): rows/filtered/cost are not estimated")
        lines = []
        for nid, parent, notused, detail in plan:
            m = re.match(r"(SCAN|SEARCH) (?:TABLE )?(\S+)(?: AS \S+)?(?: USING (COVERING )?INDEX (\S+))?(?: \((.*)\))?", detail)
            if m:
                kind, tbl, cov, idx, cond = m.groups()
                if kind == "SCAN":
                    lines.append("Seq Scan on %s" % tbl if not idx else "Index %sScan using %s on %s" % ("Only " if cov else "", idx, tbl))
                else:
                    if idx:
                        lines.append("Index %sScan using %s on %s" % ("Only " if cov else "", idx, tbl))
                        lines.append("  Index Cond: (%s)" % (cond or "..."))
                    else:
                        lines.append("Index Scan using %s_pkey on %s" % (tbl, tbl))
                        lines.append("  Index Cond: (id = ...)")
            elif "TEMP B-TREE" in detail:
                lines.insert(0, "Sort")
                lines.insert(1, "  ->  " + (lines[2] if len(lines) > 2 else "..."))
                if len(lines) > 2:
                    del lines[2]
        lines.append("-- plan derived from SQLite's planner (stand-in): cost, rows and timing are not estimated")
        return self._result(["QUERY PLAN"], [[ln] for ln in lines])

    # ------------------------------------------------------------------------------------------------------------------
    # MySQL
    # ------------------------------------------------------------------------------------------------------------------
    _MY_FOREIGN = [
        (r"::\s*[A-Za-z]", "::"), (r"\bILIKE\b", "ILIKE"), (r"\bRETURNING\b", "RETURNING"), (r"\bSERIAL\b|\bBIGSERIAL\b", "SERIAL"),
        (r"\$\d+", "$1"), (r"\bON\s+CONFLICT\b", "ON CONFLICT"), (r"\bAUTOINCREMENT\b", "AUTOINCREMENT"), (r"^\s*PRAGMA\b", "PRAGMA"),
        (r"^\s*VACUUM\b", "VACUUM"), (r"\bCREATE\s+EXTENSION\b", "CREATE EXTENSION"), (r"\bGENERATED\s+ALWAYS\s+AS\s+IDENTITY\b", "GENERATED"),
        (r"\bpg_\w+\s*\(", "pg_"), (r"^\s*\\[a-zA-Z]", "\\"),
    ]
    _MY_NOFUNC = ("strftime", "julianday", "printf", "iif", "randomblob", "typeof", "datetime", "unixepoch", "pg_sleep", "generate_series", "string_agg",
                  "date_trunc", "to_char", "array_agg", "now_utc", "coalesce_text")

    def _mysql_reject(self, text):
        for rx, label in self._MY_FOREIGN:
            if has_code(text, "mysql", rx, re.I | re.M):
                m = None
                for k, t in segments(text, "mysql"):
                    if k == "code":
                        m = re.search(rx, t, re.I | re.M)
                        if m:
                            near = _near(text, t[m.start():][:40].strip())
                            break
                line = text[: text.find(near)].count("\n") + 1 if near and near in text else 1
                raise SqlError("ERROR 1064 (42000): You have an error in your SQL syntax; check the manual that corresponds to your MySQL server version "
                               "for the right syntax to use near '%s' at line %d" % ((near or label)[:120], line), 1064)
        for fn in self._MY_NOFUNC:
            if has_code(text, "mysql", r"\b%s\s*\(" % fn):
                raise SqlError("ERROR 1305 (42000): FUNCTION lab.%s does not exist" % fn, 1305)

    def _mysql_translate(self, text):
        t = text
        t = sub_code(t, "mysql", r"\bINSERT\s+IGNORE\b", "INSERT OR IGNORE")
        t = sub_code(t, "mysql", r"\bAUTO_INCREMENT\s*=\s*\d+", "")
        t = sub_code(t, "mysql", r"\b(ENGINE|DEFAULT\s+CHARSET|CHARSET|COLLATE|ROW_FORMAT|COMMENT)\s*=\s*(\w+|'[^']*')", "")
        t = sub_code(t, "mysql", r"\b(TINY|SMALL|MEDIUM|BIG)?INT(?:EGER)?(\s*\(\s*\d+\s*\))?\s+(UNSIGNED\s+)?(NOT\s+NULL\s+)?AUTO_INCREMENT", lambda m: "INTEGER " + (m.group(4) or ""))
        t = sub_code(t, "mysql", r"\bUNSIGNED\b", "")
        t = sub_code(t, "mysql", r"\bAUTO_INCREMENT\b", "")
        t = sub_code(t, "mysql", r"\bDROP\s+INDEX\s+(\S+)\s+ON\s+\S+", r"DROP INDEX \1")
        t = sub_code(t, "mysql", r"\bCURRENT_TIMESTAMP\s*\(\s*\)", "CURRENT_TIMESTAMP")
        t = sub_code(t, "mysql", r"\bNOW\s*\(\s*\)", "now()")
        t = sub_code(t, "mysql", r"\bDEFAULT\s+now\(\)", "DEFAULT CURRENT_TIMESTAMP")
        t = sub_code(t, "mysql", r"\bON\s+UPDATE\s+CURRENT_TIMESTAMP\b", "")
        t = re.sub(r"(?is)\bENUM\s*\(([^)]*)\)", "TEXT", t)
        t = sub_all(t, "mysql", r"\bGROUP_CONCAT\s*\(\s*(?:DISTINCT\s+)?([^()]*?)(\s+ORDER\s+BY\s+[^()]*?)?\s+SEPARATOR\s+(\x00\d+\x00)\s*\)",
                    lambda m: "group_concat(%s, %s%s)" % (m.group(1).strip(), m.group(3), m.group(2) or ""))
        t = sub_all(t, "mysql", r"\bGROUP_CONCAT\s*\(\s*([^()]*?)(\s+ORDER\s+BY\s+[^()]*?)\s*\)", lambda m: "group_concat(%s, ','%s)" % (m.group(1).strip(), m.group(2)))
        t = sub_code(t, "mysql", r"\bIFNULL\b", "ifnull")
        t = sub_code(t, "mysql", r"\bCAST\s*\(([^()]*?)\s+AS\s+(?:UNSIGNED|SIGNED)(?:\s+INTEGER)?\s*\)", r"CAST(\1 AS INTEGER)")
        t = sub_code(t, "mysql", r"\bCAST\s*\(([^()]*?)\s+AS\s+(?:DECIMAL|CHAR|DATE|DATETIME)(\s*\([^)]*\))?\s*\)", r"CAST(\1 AS NUMERIC)")
        return t.strip()

    def _mysql_create_table(self, text):
        """Translate CREATE TABLE: move KEY/INDEX/UNIQUE KEY clauses out, VARCHAR(n) -> TEXT + length trigger, charset checks."""
        m = re.match(r"(?is)^(\s*CREATE\s+(?:TEMPORARY\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?)([`\"]?\w+[`\"]?)\s*\((.*)\)\s*(.*)$", text)
        if not m:
            return [text], []
        head, name, body, tail = m.groups()
        name_clean = name.strip('`"')
        cols, extra_idx, checks, mb4_cols, col_types = [], [], [], [], []
        for part in split_top(body):
            p = part.strip()
            if not p:
                continue
            km = re.match(r"(?is)^(UNIQUE\s+)?(?:KEY|INDEX)\s+([`\"]?\w+[`\"]?)\s*(?:USING\s+\w+\s*)?\((.*)\)\s*$", p)
            if km:
                uniq = "UNIQUE " if km.group(1) else ""
                extra_idx.append("CREATE %sINDEX %s ON %s (%s)" % (uniq, km.group(2), name, re.sub(r"\(\s*\d+\s*\)", "", km.group(3))))
                continue
            if re.match(r"(?is)^FULLTEXT\b", p):
                raise SqlError("ERROR 1064 (42000): FULLTEXT indexes are not supported by the stand-in engine", 1064)
            tm = re.match(r"(?is)^[`\"]?(\w+)[`\"]?\s+(\w+(?:\s*\([^)]*\))?(?:\s+unsigned)?)(.*)$", p)
            if tm and not re.match(r"(?is)^(PRIMARY|FOREIGN|CONSTRAINT|UNIQUE|CHECK)\b", p):
                col_types.append((name_clean, tm.group(1), tm.group(2).lower(), "auto_increment" if re.search(r"(?i)\bAUTO_INCREMENT\b", p) else ""))
            cm = re.match(r"(?is)^([`\"]?\w+[`\"]?)\s+(VARCHAR|CHAR)\s*\(\s*(\d+)\s*\)(.*)$", p)
            if cm:
                cn = cm.group(1).strip('`"')
                checks.append((cn, int(cm.group(3))))
                p = "%s TEXT %s" % (cm.group(1), cm.group(4))
            if re.search(r"(?i)\bCHARACTER\s+SET\s+utf8(?:mb3)?\b|\bCHARSET\s+utf8(?:mb3)?\b", p):
                cn = re.match(r"^([`\"]?\w+[`\"]?)", p).group(1).strip('`"')
                mb4_cols.append(cn)
            p = re.sub(r"(?is)\s+(CHARACTER\s+SET|CHARSET)\s+\w+", "", p)
            p = re.sub(r"(?is)\s+COLLATE\s+\w+", "", p)
            p = re.sub(r"(?is)\s+COMMENT\s+'[^']*'", "", p)
            cols.append(p)
        if re.search(r"(?i)DEFAULT\s+CHARSET\s*=\s*utf8(?:mb3)?\b|CHARSET\s*=\s*utf8(?:mb3)?\b", tail):
            for cdef in cols:
                cm = re.match(r"(?is)^([`\"]?\w+[`\"]?)\s+(TEXT)\b", cdef)
                if cm and cm.group(1).strip('`"') not in mb4_cols:
                    mb4_cols.append(cm.group(1).strip('`"'))
        for ct in col_types:
            self.con.execute("INSERT OR REPLACE INTO __lab.col_types VALUES (?,?,?,?)", ct)
        stmts = ["%s%s (%s)" % (head, name, ", ".join(cols))] + extra_idx
        trig = []
        for cn, ln in checks:
            for ev in ("INSERT", "UPDATE"):
                trig.append("CREATE TEMP TRIGGER __len_%s_%s_%s BEFORE %s ON main.%s WHEN NEW.%s IS NOT NULL AND length(NEW.%s) > %d "
                            "BEGIN SELECT RAISE(ABORT, 'ERROR 1406 (22001): Data too long for column ''%s'' at row 1'); END" % (name_clean, cn, ev.lower(), ev, name_clean, cn, cn, ln, cn))
        for cn in mb4_cols:
            for ev in ("INSERT", "UPDATE"):
                trig.append("CREATE TEMP TRIGGER __mb3_%s_%s_%s BEFORE %s ON main.%s WHEN NEW.%s IS NOT NULL AND NOT __mb4_ok(NEW.%s) "
                            "BEGIN SELECT RAISE(ABORT, 'ERROR 1366 (HY000): Incorrect string value for column ''%s'' at row 1'); END" % (name_clean, cn, ev.lower(), ev, name_clean, cn, cn, cn))
        if re.search(r"(?i)\bENUM\s*\(", text):
            pass
        return stmts, trig

    def _my_var_set(self, name, raw, scope):
        name = name.lower()
        row = self.con.execute("SELECT m.dynamic, m.min_value, m.max_value, m.kind FROM __lab.var_meta m WHERE m.name=?", (name,)).fetchone()
        exists = self.con.execute("SELECT 1 FROM performance_schema.global_variables WHERE VARIABLE_NAME=?", (name,)).fetchone()
        if not exists:
            raise SqlError("ERROR 1193 (HY000): Unknown system variable '%s'" % name, 1193)
        dynamic, lo, hi, kind = row if row else (1, None, None, "str")
        v = str(raw).strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        if scope in ("PERSIST_ONLY",):
            self.con.execute("INSERT OR REPLACE INTO __lab.pending_restart VALUES (?,?)", (name, self._my_norm(v, kind)))
            return
        if not dynamic:
            raise SqlError("ERROR 1238 (HY000): Variable '%s' is a read only variable" % name, 1238)
        norm = self._my_norm(v, kind)
        if name in ("sql_replica_skip_counter", "sql_slave_skip_counter"):
            gm = self.con.execute("SELECT VARIABLE_VALUE FROM performance_schema.global_variables WHERE VARIABLE_NAME='gtid_mode'").fetchone()
            if gm and gm[0] == "ON":
                raise SqlError("ERROR 1858 (HY000): sql_slave_skip_counter can not be set when the server is running with @@GLOBAL.GTID_MODE = ON. "
                               "Instead, for each transaction that you want to skip, generate an empty transaction with the same GTID as the transaction", 1858)
            self.con.execute("UPDATE __lab.replica_status SET Skip_Counter=?", (int(norm),))
        if name == "gtid_mode":
            order = ["OFF", "OFF_PERMISSIVE", "ON_PERMISSIVE", "ON"]
            cur = self.con.execute("SELECT VARIABLE_VALUE FROM performance_schema.global_variables WHERE VARIABLE_NAME='gtid_mode'").fetchone()[0]
            if norm not in order:
                raise SqlError("ERROR 1231 (42000): Variable 'gtid_mode' can't be set to the value of '%s'" % v, 1231)
            if abs(order.index(norm) - order.index(cur)) > 1:
                raise SqlError("ERROR 3111 (HY000): SET @@GLOBAL.GTID_MODE = %s is not allowed because %s. GTID_MODE can only be changed one step at a time: "
                               "OFF <-> OFF_PERMISSIVE <-> ON_PERMISSIVE <-> ON." % (norm, "GTID_MODE can only change one step at a time"), 3111)
            if norm in ("OFF", "OFF_PERMISSIVE") and False:
                pass
        if name == "super_read_only" and norm == "ON":
            self.con.execute("UPDATE performance_schema.global_variables SET VARIABLE_VALUE='ON' WHERE VARIABLE_NAME='read_only'")
        if name == "read_only" and norm == "OFF":
            self.con.execute("UPDATE performance_schema.global_variables SET VARIABLE_VALUE='OFF' WHERE VARIABLE_NAME='super_read_only'")
        if kind in ("int", "size", "num") and (lo is not None or hi is not None):
            num = float(norm)
            if lo is not None and num < lo:
                self._warn("Warning", 1292, "Truncated incorrect %s value: '%s'" % (name, v)); norm = str(int(lo) if kind != "num" else lo)
            elif hi is not None and num > hi:
                self._warn("Warning", 1292, "Truncated incorrect %s value: '%s'" % (name, v)); norm = str(int(hi))
        if name in ("tmp_table_size", "max_heap_table_size"):
            pass
        if scope == "SESSION":
            self.session_vars[name] = norm
            return
        self.con.execute("UPDATE performance_schema.global_variables SET VARIABLE_VALUE=? WHERE VARIABLE_NAME=?", (norm, name))
        if scope == "PERSIST":
            self.con.execute("INSERT OR REPLACE INTO __lab.pending_restart VALUES (?,?)", ("persisted:" + name, norm))

    def _my_norm(self, v, kind):
        if kind == "bool":
            lv = v.lower()
            if lv in ("on", "1", "true"):
                return "ON"
            if lv in ("off", "0", "false"):
                return "OFF"
            raise SqlError("ERROR 1231 (42000): Variable can't be set to the value of '%s'" % v, 1231)
        if kind in ("int", "size", "num"):
            sz = parse_size(v) if kind == "size" else None
            if kind == "size" and sz is not None:
                return str(sz)
            try:
                f = float(v)
            except ValueError:
                raise SqlError("ERROR 1232 (42000): Incorrect argument type to variable", 1232)
            return str(int(f)) if kind != "num" else repr(f).rstrip("0").rstrip(".") if "." in repr(f) else repr(f)
        if kind == "enum":
            return v.upper() if v.upper() in ("ROW", "MIXED", "STATEMENT", "ON", "OFF", "ON_PERMISSIVE", "OFF_PERMISSIVE", "WARN") else v
        return v

    def _sub_sysvars(self, text):
        def rep(m):
            name = m.group(2).lower()
            if name in self.session_vars and (m.group(1) or "").lower() != "global.":
                return q(self.session_vars[name])
            r = self.con.execute("SELECT VARIABLE_VALUE FROM performance_schema.global_variables WHERE VARIABLE_NAME=?", (name,)).fetchone()
            if not r:
                raise SqlError("ERROR 1193 (HY000): Unknown system variable '%s'" % name, 1193)
            v = r[0]
            return v if re.match(r"^-?\d+$", v) else q(v)
        t = sub_code(text, "mysql", r"@@((?:global|session|local)\.)?([A-Za-z_][\w.]*)", rep)

        def urep(m):
            return lit(self.user_vars.get(m.group(1).lower()))
        return sub_code(t, "mysql", r"(?<![@\w])@([A-Za-z_]\w*)", urep)

    def _run_mysql(self, text, stmt):
        raw = text.strip()
        code = re.sub(r"\s+", " ", code_only(raw, "mysql")).strip()
        up = code.upper()
        w = up.split(" ")
        if not code:
            return self._ok(0, None, "Query OK, 0 rows affected")
        if re.search(r"(?i)\b(?:information_schema|performance_schema|mysql|sys)\.|\bSHOW\b|\bDESCRIBE\b", code) and re.search(r"(?i)information_schema\.(tables|columns|statistics)", code):
            self.refresh_catalog()
        head2 = " ".join(w[:2])
        toks = code.split(" ")
        if w[0] == "USE":
            return self._ok(0, None, "Database changed")
        if w[0] == "DELIMITER":
            return self._ok(0)
        if w[0] == "SHOW":
            return self._mysql_show(raw, code, up, w)
        if w[0] in ("DESCRIBE", "DESC") or (w[0] == "EXPLAIN" and len(w) == 2 and re.match(r"^\w+$", w[1])):
            return self._mysql_describe(toks[1].strip("`;"))
        if w[0] in ("EXPLAIN",):
            inner = re.sub(r"(?is)^\s*EXPLAIN\s+(?:(?:FORMAT|ANALYZE)\s*=?\s*\w*\s+)?", "", raw)
            self._mysql_reject(inner)
            return self._explain(self._mysql_translate(self._sub_sysvars(inner)))
        if w[0] == "KILL":
            m = re.match(r"(?i)^KILL\s+(CONNECTION\s+|QUERY\s+)?(\d+)$", code)
            if not m:
                raise SqlError("ERROR 1064 (42000): You have an error in your SQL syntax near '%s' at line 1" % raw[4:], 1064)
            self._kill(int(m.group(2)), (m.group(1) or "CONNECTION").strip().upper())
            return self._ok(0, None, "Query OK, 0 rows affected")
        if w[0] == "SET" and not re.match(r"(?i)^SET\s+(NAMES|CHARACTER|TRANSACTION|FOREIGN_KEY_CHECKS|UNIQUE_CHECKS|SQL_SAFE_UPDATES|autocommit)\b", code) or (w[0] == "SET" and re.match(r"(?i)^SET\s+(?:GLOBAL|SESSION|PERSIST)", code)):
            return self._mysql_set(raw)
        if w[0] == "SET":
            m = re.match(r"(?i)^SET\s+(?:SESSION\s+)?autocommit\s*=\s*(\S+)", code)
            if m:
                self.session_vars["autocommit"] = "ON" if m.group(1).lower() in ("1", "on", "true") else "OFF"
            return self._ok(0, None, "Query OK, 0 rows affected")
        if w[0] in ("STOP", "START", "RESET") and len(w) > 1 and w[1] in ("REPLICA", "SLAVE"):
            return self._mysql_replica_cmd(w, code)
        if head2 in ("CHANGE REPLICATION", "CHANGE MASTER"):
            return self._mysql_change_source(raw)
        if w[0] == "PURGE":
            return self._mysql_purge(raw)
        if w[0] == "RESTART":
            self._mysql_restart()
            return self._ok(0, None, "Query OK, 0 rows affected")
        if w[0] == "FLUSH":
            return self._ok(0, None, "Query OK, 0 rows affected")
        if w[0] in ("ANALYZE", "OPTIMIZE", "CHECK", "REPAIR") and len(w) > 2 and w[1] == "TABLE":
            return self._mysql_maint(w[0], toks[2:])
        if w[0] in ("CREATE", "ALTER", "DROP", "GRANT", "REVOKE", "RENAME") and re.match(r"(?i)^(CREATE|ALTER|DROP)\s+USER\b|^(GRANT|REVOKE)\b|^RENAME\s+USER\b|^CREATE\s+ROLE|^DROP\s+ROLE|^SET\s+PASSWORD", code):
            return self._mysql_accounts(raw, code)
        if w[0] == "SET" and w[1:2] == ["PASSWORD"]:
            return self._ok(0, None, "Query OK, 0 rows affected")
        # ---- ordinary SQL
        self._mysql_reject(raw)
        if self.locked and re.match(r"(?is)^\s*(INSERT|UPDATE|DELETE|REPLACE|CREATE|ALTER|DROP|TRUNCATE|RENAME)\b", raw):
            sro = self.con.execute("SELECT VARIABLE_VALUE FROM performance_schema.global_variables WHERE VARIABLE_NAME='super_read_only'").fetchone()
            if sro and sro[0] == "ON":
                raise SqlError("ERROR 1290 (HY000): The MySQL server is running with the --super-read-only option so it cannot execute this statement", 1290)
        sql = self._sub_sysvars(raw)
        if re.match(r"(?i)^\s*CREATE\s+(?:TEMPORARY\s+)?TABLE\b", sql):
            sql = self._mysql_translate_pre(sql)
            stmts, trig = self._mysql_create_table(sql)
            for s in stmts:
                self._exec_one(self._mysql_translate(s))
            for tr in trig:
                self.con.execute(tr)
            return self._ok(0, None, "Query OK, 0 rows affected")
        m = re.match(r"(?is)^\s*ALTER\s+TABLE\s+([`\"]?\w+[`\"]?)\s+(.*)$", sql)
        if m:
            return self._mysql_alter(m.group(1), m.group(2), sql)
        if re.match(r"(?is)^\s*INSERT\b.*\bON\s+DUPLICATE\s+KEY\s+UPDATE\b", sql):
            sql = self._mysql_upsert(sql)
        if re.match(r"(?is)^\s*(?:ANALYZE|VACUUM)\b", sql):
            return self._ok(0, None, "Query OK, 0 rows affected")
        sql = self._mysql_translate(sql)
        if re.match(r"(?is)^\s*SELECT\b.*\bFOR\s+(UPDATE|SHARE)\b", sql):
            sql = re.sub(r"(?is)\s+FOR\s+(UPDATE|SHARE)(\s+(NOWAIT|SKIP\s+LOCKED))?\s*$", "", sql)
        if re.match(r"(?is)^\s*(START\s+TRANSACTION|BEGIN)\b", sql):
            self.xact = True
            self.con.execute("BEGIN")
            return self._ok(0, None, "Query OK, 0 rows affected")
        back = re.match(r"(?is)^\s*ROLLBACK(?:\s+(?:WORK|TRANSACTION))?\s+TO(?:\s+SAVEPOINT)?\s+(\w+)", sql)
        if back:  # undo to the savepoint only; the transaction stays open
            self.con.execute("ROLLBACK TO " + back.group(1))
            return self._ok(0, None, "Query OK, 0 rows affected")
        if re.match(r"(?is)^\s*(COMMIT|ROLLBACK)\b", sql):
            self.xact = False
            self.con.execute(sql.split()[0])
            return self._ok(0, None, "Query OK, 0 rows affected")
        cur = self._exec_one(sql)
        res = self._cursor_result(cur)
        if "columns" not in res:
            res["message"] = "Query OK, %d row%s affected" % (res["changes"], "" if res["changes"] == 1 else "s")
            if re.match(r"(?is)^\s*INSERT\b", sql):
                self.last_insert_id = cur.lastrowid or 0
        return res

    def _priv_snapshot(self):
        """Table privileges of the current role, computed up front: SQLite does not allow running queries from inside the authorizer callback."""
        if not (self.dialect == "postgresql" and self.role is not None and not self._role_is_super()):
            self._allowed = None
            return
        allowed = set()
        for (t,) in self.con.execute("SELECT name FROM main.sqlite_master WHERE type IN ('table','view')").fetchall():
            for p in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                if self._has_priv(self.role, t, p):
                    allowed.add((t, p))
        self._allowed = allowed

    def _exec_one(self, sql):
        self._priv_snapshot()
        self.con.set_authorizer(self._auth)
        try:
            return self.con.execute(sql)
        except sqlite3.Error as exc:
            if self._pending_error is not None:
                raise self._pending_error
            raise SqlError(translate_error(self.dialect, exc, sql))
        finally:
            self.con.set_authorizer(None)

    def _mysql_translate_pre(self, sql):
        return sql

    def _mysql_upsert(self, sql):
        m = re.match(r"(?is)^(.*?)\s+ON\s+DUPLICATE\s+KEY\s+UPDATE\s+(.*)$", sql)
        head, sets = m.group(1), m.group(2)
        sets = re.sub(r"(?i)\bVALUES\s*\(\s*([`\"]?\w+[`\"]?)\s*\)", r"excluded.\1", sets)
        return "%s ON CONFLICT DO UPDATE SET %s" % (head, sets)

    def _mysql_alter(self, tname, rest, sql):
        t = tname.strip('`"')
        clauses = [c.strip() for c in split_top(rest)]
        for cl in clauses:
            m = re.match(r"(?is)^ADD\s+(UNIQUE\s+)?(?:KEY|INDEX)\s+([`\"]?\w+[`\"]?)\s*\((.*)\)$", cl)
            if m:
                self._exec_one("CREATE %sINDEX %s ON %s (%s)" % ("UNIQUE " if m.group(1) else "", m.group(2), t, re.sub(r"\(\s*\d+\s*\)", "", m.group(3))))
                continue
            m = re.match(r"(?is)^DROP\s+(?:INDEX|KEY)\s+([`\"]?\w+[`\"]?)$", cl)
            if m:
                self._exec_one("DROP INDEX %s" % m.group(1))
                continue
            m = re.match(r"(?is)^ADD\s+(?:COLUMN\s+)?(.*)$", cl)
            if m and not re.match(r"(?is)^(PRIMARY|FOREIGN|CONSTRAINT|UNIQUE|CHECK)\b", m.group(1)):
                self._exec_one("ALTER TABLE %s ADD COLUMN %s" % (t, self._mysql_translate(re.sub(r"(?is)\s+AFTER\s+\w+|\s+FIRST\b", "", m.group(1)))))
                continue
            m = re.match(r"(?is)^(MODIFY|CHANGE)\s+(?:COLUMN\s+)?(.*)$", cl)
            if m:
                self._mysql_modify(t, m.group(1).upper(), m.group(2))
                continue
            m = re.match(r"(?is)^DROP\s+(?:COLUMN\s+)?(\w+)$", cl)
            if m:
                self._exec_one("ALTER TABLE %s DROP COLUMN %s" % (t, m.group(1)))
                continue
            m = re.match(r"(?is)^RENAME\s+(?:TO\s+|AS\s+)?(\w+)$", cl)
            if m:
                self._exec_one("ALTER TABLE %s RENAME TO %s" % (t, m.group(1)))
                continue
            m = re.match(r"(?is)^CONVERT\s+TO\s+CHARACTER\s+SET\s+(\w+)", cl)
            if m:
                if m.group(1).lower().startswith("utf8mb4"):
                    for (n,) in self.con.execute("SELECT name FROM temp.sqlite_master WHERE type='trigger' AND name LIKE '__mb3_%s_%%'" % t).fetchall():
                        self.con.execute("DROP TRIGGER temp.%s" % n)
                continue
            if re.match(r"(?is)^(ENGINE\s*=|ALGORITHM\s*=|LOCK\s*=|AUTO_INCREMENT\s*=|DEFAULT\s+CHARSET|COMMENT)", cl):
                continue
            m = re.match(r"(?is)^ADD\s+(?:CONSTRAINT\s+\w+\s+)?FOREIGN\s+KEY", cl)
            if m:
                raise SqlError("ERROR 1064 (42000): ADD FOREIGN KEY on an existing table is not supported by the stand-in engine (SQLite cannot alter constraints in place); define it in CREATE TABLE.", 1064)
            raise SqlError("ERROR 1064 (42000): You have an error in your SQL syntax; this ALTER TABLE clause is not supported by the stand-in engine near '%s' at line 1" % cl[:60], 1064)
        return self._ok(0, None, "Query OK, 0 rows affected")

    def _mysql_modify(self, t, kind, spec):
        spec = spec.strip()
        m = re.match(r"(?is)^(\w+)\s+(?:(\w+)\s+)?(VARCHAR|CHAR)\s*\(\s*(\d+)\s*\)", spec if kind == "CHANGE" else "x " + spec)
        name = re.match(r"^[`\"]?(\w+)", spec).group(1)
        lm = re.search(r"(?i)\b(?:VAR)?CHAR\s*\(\s*(\d+)\s*\)", spec)
        for ev in ("insert", "update"):
            self.con.execute("DROP TRIGGER IF EXISTS temp.__len_%s_%s_%s" % (t, name, ev))
            if lm:
                self.con.execute("CREATE TEMP TRIGGER __len_%s_%s_%s BEFORE %s ON main.%s WHEN NEW.%s IS NOT NULL AND length(NEW.%s) > %s "
                                 "BEGIN SELECT RAISE(ABORT, 'ERROR 1406 (22001): Data too long for column ''%s'' at row 1'); END" % (t, name, ev, ev.upper(), t, name, name, lm.group(1), name))
        tm = re.match(r"(?is)^[`\"]?(\w+)[`\"]?\s+(\w+(?:\s*\([^)]*\))?(?:\s+unsigned)?)", spec)
        if tm:
            self.con.execute("INSERT OR REPLACE INTO __lab.col_types VALUES (?,?,?,?)", (t, name, tm.group(2).lower(), ""))
        return None

    def _mysql_set(self, raw):
        body = re.sub(r"(?is)^\s*SET\s+", "", raw).strip()
        for item in split_top(body):
            item = item.strip()
            m = re.match(r"(?is)^(GLOBAL|SESSION|PERSIST_ONLY|PERSIST|LOCAL)?\s*([A-Za-z_][\w.]*)\s*(?:=|:=)\s*(.+)$", item)
            m2 = re.match(r"(?is)^@@(global|session|persist_only|persist|local)?\.?([A-Za-z_][\w.]*)\s*(?:=|:=)\s*(.+)$", item)
            m3 = re.match(r"(?is)^@([A-Za-z_]\w*)\s*(?::=|=)\s*(.+)$", item)
            if m3:
                val = self._sub_sysvars(m3.group(2))
                r = self.con.execute("SELECT " + val).fetchone()
                self.user_vars[m3.group(1).lower()] = r[0]
                continue
            if m2:
                scope, name, val = (m2.group(1) or "SESSION").upper(), m2.group(2), m2.group(3)
            elif m:
                scope, name, val = (m.group(1) or "SESSION").upper(), m.group(2), m.group(3)
            else:
                raise SqlError("ERROR 1064 (42000): You have an error in your SQL syntax; check the manual that corresponds to your MySQL server version for the right syntax to use near '%s' at line 1" % item[:60], 1064)
            if scope == "LOCAL":
                scope = "SESSION"
            val = val.strip()
            if re.match(r"(?i)^(DEFAULT)$", val):
                continue
            self._my_var_set(name, val, scope)
        warns = self.con.execute("SELECT COUNT(*) FROM __lab.warnings").fetchone()[0]
        return self._ok(0, None, "Query OK, 0 rows affected" + (", %d warning" % warns if warns else ""))

    def _mysql_show(self, raw, code, up, w):
        like = None
        m = re.search(r"(?i)\bLIKE\s+('(?:[^']|'')*')", raw)
        if m:
            like = m.group(1)[1:-1].replace("''", "'")
        scope_global = "GLOBAL" in w[:3]
        rest = " ".join(w[1:])
        rest_o = " ".join(code.split(" ")[1:])
        if re.match(r"^(DATABASES|SCHEMAS)\b", rest):
            return self._result(["Database"], [[d] for d in ("information_schema", "lab", "mysql", "performance_schema", "sys")])
        if re.match(r"^(FULL )?TABLES\b", rest):
            rows = [r[0] for r in self.con.execute("SELECT name FROM main.sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()]
            if like:
                rows = [r for r in rows if re.match("^" + re.escape(like).replace("%", ".*").replace("_", ".") + "$", r)]
            return self._result(["Tables_in_lab"], [[r] for r in rows])
        m2 = re.match(r"(?i)^(?:FULL )?(?:COLUMNS|FIELDS) (?:FROM|IN) `?(\w+)`?", rest_o)
        if m2:
            return self._mysql_describe(m2.group(1))
        m2 = re.match(r"(?i)^(?:INDEX|INDEXES|KEYS) (?:FROM|IN) `?(\w+)`?", rest_o)
        if m2:
            t = m2.group(1)
            self._require_table(t)
            rows = []
            pk = [c for c in self.con.execute('PRAGMA main.table_info("%s")' % t).fetchall() if c[5]]
            for i, c in enumerate(sorted(pk, key=lambda c: c[5])):
                rows.append([t, 0, "PRIMARY", i + 1, c[1], "A", None, "BTREE"])
            for idx in self.con.execute('PRAGMA main.index_list("%s")' % t).fetchall():
                if idx[3] == "pk":
                    continue
                for sq, ic in enumerate(self.con.execute('PRAGMA main.index_info("%s")' % idx[1]).fetchall()):
                    rows.append([t, 0 if idx[2] else 1, idx[1], sq + 1, ic[2], "A", None, "BTREE"])
            return self._result(["Table", "Non_unique", "Key_name", "Seq_in_index", "Column_name", "Collation", "Cardinality", "Index_type"], rows)
        m2 = re.match(r"(?i)^CREATE TABLE `?(\w+)`?", rest_o)
        if m2:
            t = m2.group(1)
            self._require_table(t)
            sql = self.con.execute("SELECT sql FROM main.sqlite_master WHERE name=?", (t,)).fetchone()[0]
            return self._result(["Table", "Create Table"], [[t, sql + "\n-- (stored SQLite definition: the stand-in does not reproduce MySQL's SHOW CREATE TABLE text)"]])
        if re.match(r"^(FULL )?PROCESSLIST", rest):
            rows = self.con.execute("SELECT ID, USER, HOST, DB, COMMAND, TIME, STATE, INFO FROM information_schema.processlist ORDER BY ID").fetchall()
            return self._result(["Id", "User", "Host", "db", "Command", "Time", "State", "Info"], rows)
        if re.match(r"^(GLOBAL |SESSION )?VARIABLES", rest):
            rows = [(n, self.session_vars.get(n.lower(), v) if not scope_global else v) for n, v in self.con.execute("SELECT VARIABLE_NAME, VARIABLE_VALUE FROM performance_schema.global_variables ORDER BY VARIABLE_NAME").fetchall()]
            if like:
                rx = re.compile("^" + re.escape(like).replace("\\%", ".*").replace("%", ".*").replace("\\_", ".").replace("_", ".") + "$", re.I)
                rows = [r for r in rows if rx.match(r[0])]
            return self._result(["Variable_name", "Value"], rows)
        if re.match(r"^(GLOBAL |SESSION )?STATUS", rest):
            rows = self.con.execute("SELECT VARIABLE_NAME, VARIABLE_VALUE FROM performance_schema.global_status ORDER BY VARIABLE_NAME").fetchall()
            if like:
                rx = re.compile("^" + re.escape(like).replace("\\%", ".*").replace("%", ".*").replace("\\_", ".").replace("_", ".") + "$", re.I)
                rows = [r for r in rows if rx.match(r[0])]
            return self._result(["Variable_name", "Value"], rows)
        if re.match(r"^(REPLICA|SLAVE) STATUS", rest):
            cur = self.con.execute("SELECT * FROM __lab.replica_status")
            cols = [d[0] for d in cur.description if d[0] not in ("Source_Password", "Skip_Counter")]
            rows = self.con.execute("SELECT %s FROM __lab.replica_status" % ", ".join(cols)).fetchall()
            if "SLAVE" in rest:
                cols = [c.replace("Replica", "Slave").replace("Source", "Master") for c in cols]
            return self._result(cols, rows)
        if re.match(r"^(BINARY|MASTER) LOGS|^BINARY LOG STATUS", rest):
            return self._result(["Log_name", "File_size", "Encrypted"], self.con.execute("SELECT Log_name, File_size, Encrypted FROM __lab.binlogs ORDER BY Log_name").fetchall())
        if re.match(r"^GRANTS", rest):
            return self._mysql_show_grants(raw)
        if re.match(r"^WARNINGS", rest):
            rows = self.con.execute("SELECT Level, Code, Message FROM __lab.warnings").fetchall()
            return self._result(["Level", "Code", "Message"], rows)
        if re.match(r"^ENGINE INNODB STATUS", rest):
            return self._result(["Type", "Name", "Status"], [["InnoDB", "", "(not modelled by the stand-in: use information_schema.innodb_trx and sys.innodb_lock_waits)"]])
        if re.match(r"^(ENGINES|CHARACTER SET|COLLATION)", rest):
            return self._result(["Engine", "Support"], [["InnoDB", "DEFAULT"]])
        raise SqlError("ERROR 1064 (42000): You have an error in your SQL syntax; check the manual that corresponds to your MySQL server version for the right syntax to use near '%s' at line 1" % raw[4:].strip()[:100], 1064)

    def _require_table(self, t):
        if not self.con.execute("SELECT 1 FROM main.sqlite_master WHERE name=? AND type IN ('table','view')", (t,)).fetchone():
            raise SqlError(("ERROR 1146 (42S02): Table 'lab.%s' doesn't exist" % t) if self.dialect == "mysql" else 'ERROR:  relation "%s" does not exist' % t)

    def _mysql_describe(self, t):
        self._require_table(t)
        idx_cols = set()
        for idx in self.con.execute('PRAGMA main.index_list("%s")' % t).fetchall():
            for ic in self.con.execute('PRAGMA main.index_info("%s")' % idx[1]).fetchall():
                idx_cols.add((ic[2], bool(idx[2])))
        rows = []
        for c in self.con.execute('PRAGMA main.table_info("%s")' % t).fetchall():
            key = "PRI" if c[5] else ("UNI" if (c[1], True) in idx_cols else ("MUL" if any(n == c[1] for n, u in idx_cols) else ""))
            ct = self.con.execute("SELECT type, extra FROM __lab.col_types WHERE tbl=? AND col=?", (t, c[1])).fetchone()
            rows.append([c[1], ct[0] if ct else (c[2] or "text").lower(), "NO" if c[3] or c[5] else "YES", key, c[4], (ct[1] if ct else "")])
        return self._result(["Field", "Type", "Null", "Key", "Default", "Extra"], rows)

    def _mysql_replica_cmd(self, w, code):
        verb, which = w[0], " ".join(w[2:])
        io = "SQL" not in which
        sql_ = "IO" not in which
        if verb in ("START", "STOP"):
            val = "Yes" if verb == "START" else "No"
            sets = []
            if io:
                sets.append("Replica_IO_Running='%s'" % val)
            if sql_:
                sets.append("Replica_SQL_Running='%s'" % val)
            self.con.execute("UPDATE __lab.replica_status SET " + ", ".join(sets))
        else:
            running = self.con.execute("SELECT Replica_IO_Running, Replica_SQL_Running FROM __lab.replica_status").fetchone()
            if running and "Yes" in running:
                raise SqlError("ERROR 3081 (HY000): This operation cannot be performed with a running replica sql thread; run STOP REPLICA SQL_THREAD first", 3081)
            self.con.execute("UPDATE __lab.replica_status SET Last_Errno=0, Last_Error='', Last_IO_Errno=0, Last_IO_Error='', Last_SQL_Errno=0, Last_SQL_Error=''" + (", Source_Host=NULL, Source_User=NULL, Source_Password=NULL, Source_Log_File=NULL, Auto_Position=0" if "ALL" in w else ""))
            if "ALL" in w:
                self.con.execute("UPDATE __lab.replica_status SET Replica_IO_State='', Seconds_Behind_Source=NULL")
        return self._ok(0, None, "Query OK, 0 rows affected")

    def _mysql_change_source(self, raw):
        running = self.con.execute("SELECT Replica_IO_Running FROM __lab.replica_status").fetchone()
        if running and running[0] == "Yes":
            raise SqlError("ERROR 3081 (HY000): This operation cannot be performed with a running replica io thread; run STOP REPLICA IO_THREAD FOR CHANNEL '' first.", 3081)
        body = re.sub(r"(?is)^\s*CHANGE\s+(?:REPLICATION\s+SOURCE|MASTER)\s+TO\s+", "", raw)
        colmap = {"SOURCE_HOST": "Source_Host", "MASTER_HOST": "Source_Host", "SOURCE_USER": "Source_User", "MASTER_USER": "Source_User",
                  "SOURCE_PASSWORD": "Source_Password", "MASTER_PASSWORD": "Source_Password", "SOURCE_PORT": "Source_Port", "MASTER_PORT": "Source_Port",
                  "SOURCE_LOG_FILE": "Source_Log_File", "MASTER_LOG_FILE": "Source_Log_File", "SOURCE_LOG_POS": "Read_Source_Log_Pos", "MASTER_LOG_POS": "Read_Source_Log_Pos",
                  "SOURCE_AUTO_POSITION": "Auto_Position", "MASTER_AUTO_POSITION": "Auto_Position"}
        given = {re.match(r"(?is)^\s*(\w+)", i).group(1).upper() for i in split_top(body) if re.match(r"(?is)^\s*(\w+)", i)}
        auto = re.search(r"(?i)(?:SOURCE|MASTER)_AUTO_POSITION\s*=\s*1", body)
        if auto and given & {"SOURCE_LOG_FILE", "SOURCE_LOG_POS", "MASTER_LOG_FILE", "MASTER_LOG_POS", "RELAY_LOG_FILE", "RELAY_LOG_POS"}:
            raise SqlError("ERROR 1776 (HY000): Parameters SOURCE_LOG_FILE, SOURCE_LOG_POS, RELAY_LOG_FILE and RELAY_LOG_POS cannot be set when SOURCE_AUTO_POSITION is active.", 1776)
        for item in split_top(body):
            m = re.match(r"(?is)^\s*(\w+)\s*=\s*(.+?)\s*$", item)
            if not m or m.group(1).upper() not in colmap:
                raise SqlError("ERROR 1064 (42000): You have an error in your SQL syntax; check the manual that corresponds to your MySQL server version for the right syntax to use near '%s' at line 1" % item.strip()[:60], 1064)
            col, val = colmap[m.group(1).upper()], m.group(2)
            if val.startswith("'"):
                val = val[1:-1].replace("''", "'")
            self.con.execute("UPDATE __lab.replica_status SET %s=?" % col, (val,))
        return self._ok(0, None, "Query OK, 0 rows affected")

    def _mysql_purge(self, raw):
        m = re.match(r"(?is)^\s*PURGE\s+(?:BINARY|MASTER)\s+LOGS\s+TO\s+'([^']+)'\s*$", raw)
        if not m:
            m2 = re.match(r"(?is)^\s*PURGE\s+(?:BINARY|MASTER)\s+LOGS\s+BEFORE\s+'([^']+)'\s*$", raw)
            if m2:
                raise SqlError("ERROR 1064 (42000): PURGE BINARY LOGS BEFORE <datetime> is not modelled by the stand-in; use PURGE BINARY LOGS TO 'mysql-bin.NNNNNN'", 1064)
            raise SqlError("ERROR 1064 (42000): You have an error in your SQL syntax near '%s' at line 1" % raw[5:60], 1064)
        target = m.group(1)
        if not self.con.execute("SELECT 1 FROM __lab.binlogs WHERE Log_name=?", (target,)).fetchone():
            raise SqlError("ERROR 1373 (HY000): Target log not found in binlog index", 1373)
        n = self.con.execute("DELETE FROM __lab.binlogs WHERE Log_name < ?", (target,)).rowcount
        return self._ok(n, None, "Query OK, 0 rows affected")

    def _mysql_maint(self, op, rest):
        t = rest[0].strip("`;")
        self._require_table(t)
        opn = {"ANALYZE": "analyze", "OPTIMIZE": "optimize", "CHECK": "check", "REPAIR": "repair"}[op]
        if op == "ANALYZE":
            self.con.execute("ANALYZE")
        return self._result(["Table", "Op", "Msg_type", "Msg_text"], [["lab." + t, opn, "status", "OK"]])

    # -- accounts -------------------------------------------------------------------------------------------------------
    def _acct(self, s):
        s = s.strip().rstrip(";")
        m = re.match(r"(?is)^'([^']*)'(?:@'([^']*)')?$|^`?([\w.%-]+)`?(?:@`?'?([\w.%-]+)'?`?)?$", s)
        if not m:
            raise SqlError("ERROR 1064 (42000): You have an error in your SQL syntax near '%s'" % s[:40], 1064)
        if m.group(1) is not None:
            return m.group(1), m.group(2) or "%"
        return m.group(3), m.group(4) or "%"

    def _mysql_accounts(self, raw, code):
        up = code.upper()
        c = self.con
        if up.startswith("CREATE USER"):
            m = re.match(r"(?is)^CREATE\s+USER\s+(IF\s+NOT\s+EXISTS\s+)?(\S+)(.*)$", raw.strip())
            user, host = self._acct(m.group(2))
            if c.execute("SELECT 1 FROM mysql.user WHERE User=? AND Host=?", (user, host)).fetchone():
                if m.group(1):
                    return self._ok(0, None, "Query OK, 0 rows affected, 1 warning")
                raise SqlError("ERROR 1396 (HY000): Operation CREATE USER failed for '%s'@'%s'" % (user, host), 1396)
            mc = re.search(r"(?i)MAX_USER_CONNECTIONS\s+(\d+)", m.group(3))
            c.execute("INSERT INTO mysql.user (Host, User, max_user_connections, authentication_string) VALUES (?,?,?,?)", (host, user, int(mc.group(1)) if mc else 0, "***" if re.search(r"(?i)IDENTIFIED", m.group(3)) else ""))
            c.execute("INSERT INTO mysql.privs VALUES (?,?,'global',NULL,NULL,'USAGE',0)", (user, host))
            return self._ok(0, None, "Query OK, 0 rows affected")
        if up.startswith("ALTER USER"):
            m = re.match(r"(?is)^ALTER\s+USER\s+(IF\s+EXISTS\s+)?(\S+)(.*)$", raw.strip())
            user, host = self._acct(m.group(2))
            if not c.execute("SELECT 1 FROM mysql.user WHERE User=? AND Host=?", (user, host)).fetchone():
                raise SqlError("ERROR 1396 (HY000): Operation ALTER USER failed for '%s'@'%s'" % (user, host), 1396)
            rest = m.group(3)
            mc = re.search(r"(?i)MAX_USER_CONNECTIONS\s+(\d+)", rest)
            if mc:
                c.execute("UPDATE mysql.user SET max_user_connections=? WHERE User=? AND Host=?", (int(mc.group(1)), user, host))
            if re.search(r"(?i)ACCOUNT\s+LOCK", rest):
                c.execute("UPDATE mysql.user SET account_locked='Y' WHERE User=? AND Host=?", (user, host))
            if re.search(r"(?i)ACCOUNT\s+UNLOCK", rest):
                c.execute("UPDATE mysql.user SET account_locked='N' WHERE User=? AND Host=?", (user, host))
            if re.search(r"(?i)PASSWORD\s+EXPIRE", rest):
                c.execute("UPDATE mysql.user SET password_expired='Y' WHERE User=? AND Host=?", (user, host))
            if re.search(r"(?i)IDENTIFIED\s+BY", rest):
                c.execute("UPDATE mysql.user SET password_expired='N', authentication_string='***' WHERE User=? AND Host=?", (user, host))
            return self._ok(0, None, "Query OK, 0 rows affected")
        if up.startswith("DROP USER"):
            m = re.match(r"(?is)^DROP\s+USER\s+(IF\s+EXISTS\s+)?(.+)$", raw.strip())
            for a in split_top(m.group(2)):
                user, host = self._acct(a)
                n = c.execute("DELETE FROM mysql.user WHERE User=? AND Host=?", (user, host)).rowcount
                if not n and not m.group(1):
                    raise SqlError("ERROR 1396 (HY000): Operation DROP USER failed for '%s'@'%s'" % (user, host), 1396)
                c.execute("DELETE FROM mysql.privs WHERE user=? AND host=?", (user, host))
            return self._ok(0, None, "Query OK, 0 rows affected")
        m0 = re.match(r"(?is)^REVOKE\s+ALL(?:\s+PRIVILEGES)?\s*,\s*GRANT\s+OPTION\s+FROM\s+(.+)$", raw.strip())
        if m0:
            for a in split_top(m0.group(1)):
                user, host = self._acct(a)
                if not c.execute("SELECT 1 FROM mysql.user WHERE User=? AND Host=?", (user, host)).fetchone():
                    raise SqlError("ERROR 1141 (42000): There is no such grant defined for user '%s' on host '%s'" % (user, host), 1141)
                c.execute("DELETE FROM mysql.privs WHERE user=? AND host=?", (user, host))
                c.execute("INSERT INTO mysql.privs VALUES (?,?,'global',NULL,NULL,'USAGE',0)", (user, host))
            return self._ok(0, None, "Query OK, 0 rows affected")
        m = re.match(r"(?is)^(GRANT|REVOKE)\s+(.+?)\s+ON\s+(\S+)\s+(?:TO|FROM)\s+(\S+)(\s+WITH\s+GRANT\s+OPTION)?\s*$", raw.strip())
        if not m:
            raise SqlError("ERROR 1064 (42000): You have an error in your SQL syntax; check the manual that corresponds to your MySQL server version for the right syntax to use near '%s' at line 1" % raw[5:80], 1064)
        verb, privs, obj, acct, wgo = m.groups()
        user, host = self._acct(acct)
        if not c.execute("SELECT 1 FROM mysql.user WHERE User=? AND Host=?", (user, host)).fetchone():
            if verb.upper() == "GRANT":
                raise SqlError("ERROR 1410 (42000): You are not allowed to create a user with GRANT", 1410)
            raise SqlError("ERROR 1141 (42000): There is no such grant defined for user '%s' on host '%s'" % (user, host), 1141)
        obj = obj.replace("`", "")
        if obj == "*.*":
            level, db, tbl = "global", None, None
        elif obj.endswith(".*"):
            level, db, tbl = "db", obj[:-2], None
        else:
            db, _, tbl = obj.rpartition(".")
            level, db = "table", db or "lab"
        plist = [p.strip().upper() for p in split_top(privs)]
        if "ALL" in plist or "ALL PRIVILEGES" in plist:
            plist = ["ALL PRIVILEGES"]
        for p in plist:
            if p == "GRANT OPTION":
                c.execute("UPDATE mysql.privs SET grantable=? WHERE user=? AND host=? AND level=? AND COALESCE(db,'')=COALESCE(?,'') AND COALESCE(tbl,'')=COALESCE(?,'')",
                          (1 if verb.upper() == "GRANT" else 0, user, host, level, db, tbl))
                continue
            if verb.upper() == "GRANT":
                c.execute("DELETE FROM mysql.privs WHERE user=? AND host=? AND level=? AND COALESCE(db,'')=COALESCE(?,'') AND COALESCE(tbl,'')=COALESCE(?,'') AND privilege=?", (user, host, level, db, tbl, p))
                c.execute("INSERT INTO mysql.privs VALUES (?,?,?,?,?,?,?)", (user, host, level, db, tbl, p, 1 if wgo else 0))
            else:
                n = c.execute("DELETE FROM mysql.privs WHERE user=? AND host=? AND level=? AND COALESCE(db,'')=COALESCE(?,'') AND COALESCE(tbl,'')=COALESCE(?,'') AND (privilege=? OR ?='ALL PRIVILEGES')", (user, host, level, db, tbl, p, p)).rowcount
                if p == "ALL PRIVILEGES" or n == 0 and level != "global":
                    pass
        return self._ok(0, None, "Query OK, 0 rows affected")

    def _mysql_show_grants(self, raw):
        m = re.search(r"(?is)\bFOR\s+(\S+)", raw)
        user, host = self._acct(m.group(1)) if m else ("root", "localhost")
        if not self.con.execute("SELECT 1 FROM mysql.user WHERE User=? AND Host=?", (user, host)).fetchone():
            raise SqlError("ERROR 1141 (42000): There is no such grant defined for user '%s' on host '%s'" % (user, host), 1141)
        grouped = {}
        for level, db, tbl, priv, g in self.con.execute("SELECT level, db, tbl, privilege, grantable FROM mysql.privs WHERE user=? AND host=? ORDER BY CASE level WHEN 'global' THEN 0 WHEN 'db' THEN 1 ELSE 2 END, db, tbl, privilege", (user, host)).fetchall():
            grouped.setdefault((level, db, tbl, g), []).append(priv)
        lines = []
        for (level, db, tbl, g), privs in grouped.items():
            target = "*.*" if level == "global" else ("`%s`.*" % db if level == "db" else "`%s`.`%s`" % (db, tbl))
            lines.append("GRANT %s ON %s TO `%s`@`%s`%s" % (", ".join(privs), target, user, host, " WITH GRANT OPTION" if g else ""))
        return self._result(["Grants for %s@%s" % (user, host)], [[ln] for ln in lines])

    # ------------------------------------------------------------------------------------------------------------------
    # PostgreSQL
    # ------------------------------------------------------------------------------------------------------------------
    _PG_FOREIGN = [
        (r"`", "`"), (r"\bAUTO_INCREMENT\b", "AUTO_INCREMENT"), (r"\bENGINE\s*=", "ENGINE"), (r"\bUNSIGNED\b", "UNSIGNED"),
        (r"\bON\s+DUPLICATE\s+KEY\b", "ON DUPLICATE KEY"), (r"\bINSERT\s+IGNORE\b", "IGNORE"), (r"^\s*SHOW\s+(DATABASES|TABLES|PROCESSLIST|GRANTS|VARIABLES|STATUS)\b", "SHOW"),
        (r"^\s*PRAGMA\b", "PRAGMA"), (r"^\s*DESCRIBE\b|^\s*DESC\s+\w+\s*$", "DESCRIBE"), (r"^\s*USE\s+\w+", "USE"), (r"\bAUTOINCREMENT\b", "AUTOINCREMENT"),
        (r"^\s*KILL\b", "KILL"),
        (r"^\s*(?:START|STOP)\s+(?:REPLICA|SLAVE)\b", "START"), (r"^\s*CHANGE\s+(?:REPLICATION|MASTER)\b", "CHANGE"),
    ]
    _PG_NOFUNC = ("strftime", "julianday", "printf", "iif", "randomblob", "typeof", "datetime", "unixepoch", "ifnull", "group_concat", "date_format", "datediff", "unix_timestamp", "curdate", "sleep", "found_rows")

    def _pg_reject(self, text):
        for rx, label in self._PG_FOREIGN:
            for k, t in segments(text, "postgresql"):
                if k == "ident" and label == "`" and t.startswith("`"):
                    raise SqlError('ERROR:  syntax error at or near "`"', 0)
                if k == "code":
                    m = re.search(rx, t, re.I | re.M)
                    if m and label != "`":
                        tok = t[m.start():].split()[0] if t[m.start():].split() else label
                        if label in ("AUTO_INCREMENT", "UNSIGNED", "IGNORE"):
                            tok = label if label != "IGNORE" else "IGNORE"
                        raise SqlError('ERROR:  syntax error at or near "%s"' % tok.rstrip("(").strip(), 0)
        if has_code(text, "postgresql", r"/\s*0(?![\d.])"):
            raise SqlError("ERROR:  division by zero", 0)
        for fn in self._PG_NOFUNC:
            if has_code(text, "postgresql", r"\b%s\s*\(" % fn):
                raise SqlError("ERROR:  function %s() does not exist\nHINT:  No function matches the given name and argument types. You might need to add explicit type casts." % fn, 0)

    @staticmethod
    def _interval_seconds(num, unit):
        return float(num) * {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600, "day": 86400, "week": 604800}[unit.lower()]

    def _pg_translate(self, sql):
        t = re.sub(r"(?i)\b(?:now\s*\(\s*\)|current_timestamp)\s*-\s*interval\s*'(\d+(?:\.\d+)?)\s*(second|sec|minute|min|hour|day|week)s?'",
                   lambda m: "datetime('now', '-%d seconds')" % self._interval_seconds(m.group(1), m.group(2)), sql)
        t = re.sub(r"(?i)\binterval\s*'(\d+(?:\.\d+)?)\s*(second|sec|minute|min|hour|day|week)s?'", lambda m: str(int(self._interval_seconds(m.group(1), m.group(2)))), t)
        t = sub_code(t, "postgresql", r"\b(?:now\s*\(\s*\)|current_timestamp)\s*-\s*([A-Za-z_][\w.]*)\b(?!\s*\()", r"__age(\1)")
        t = sub_code(t, "postgresql", r"\bBIGSERIAL\s+PRIMARY\s+KEY", "INTEGER PRIMARY KEY")
        t = sub_code(t, "postgresql", r"\bSERIAL\s+PRIMARY\s+KEY", "INTEGER PRIMARY KEY")
        t = sub_code(t, "postgresql", r"\b(BIGSERIAL|SERIAL|SMALLSERIAL)\b", "INTEGER")
        t = sub_code(t, "postgresql", r"\b(?:BIGINT|INTEGER|INT|SMALLINT)\s+GENERATED\s+(?:ALWAYS|BY\s+DEFAULT)\s+AS\s+IDENTITY(?:\s*\([^)]*\))?\s+PRIMARY\s+KEY", "INTEGER PRIMARY KEY")
        t = sub_code(t, "postgresql", r"\bGENERATED\s+(?:ALWAYS|BY\s+DEFAULT)\s+AS\s+IDENTITY(?:\s*\([^)]*\))?", "")
        t = sub_code(t, "postgresql", r"\bTIMESTAMP(?:TZ)?(?:\s*\(\d+\))?(?:\s+(?:WITH|WITHOUT)\s+TIME\s+ZONE)?", "TIMESTAMP")
        t = sub_code(t, "postgresql", r"\bDOUBLE\s+PRECISION\b", "REAL")
        t = sub_code(t, "postgresql", r"\bILIKE\b", "LIKE")
        t = sub_code(t, "postgresql", r"\bCREATE\s+(UNIQUE\s+)?INDEX\s+CONCURRENTLY\b", lambda m: "CREATE %sINDEX" % (m.group(1) or ""))
        t = sub_code(t, "postgresql", r"\bDROP\s+INDEX\s+CONCURRENTLY\b", "DROP INDEX")
        t = sub_code(t, "postgresql", r"\bstring_agg\s*\(", "group_concat(")
        t = sub_code(t, "postgresql", r"\bcurrent_user\b(?!\s*\()", "'postgres'" if self.role is None else q(self.role))
        t = sub_code(t, "postgresql", r"\bsession_user\b", "'postgres'" if self.role is None else q(self.role))
        t = sub_all(t, "postgresql", r"\bDEFAULT\s+now\s*\(\s*\)", "DEFAULT CURRENT_TIMESTAMP")
        t = sub_all(t, "postgresql", r"\bextract\s*\(\s*(\w+)\s+from\s+((?:[^()]|\([^()]*\))+?)\)", r"__extract('\1', \2)")
        t = sub_all(t, "postgresql", r"\bgenerate_series\s*\(\s*([^(),]+?)\s*,\s*([^(),]+?)\s*\)",
                    r"(WITH RECURSIVE __g(generate_series) AS (SELECT \1 UNION ALL SELECT generate_series+1 FROM __g WHERE generate_series<\2) SELECT generate_series FROM __g)")
        # casts: operand::type
        operand = r"(\([^()]*\)|\x00\d+\x00|[A-Za-z_][\w.]*\([^()]*\)|[A-Za-z_][\w.]*|-?\d+(?:\.\d+)?)"
        for _ in range(4):
            t2 = sub_all(t, "postgresql", operand + r"\s*::\s*(\w+)(?:\s*\(\s*\d+(?:\s*,\s*\d+)?\s*\))?", self._cast_sub)
            if t2 == t:
                break
            t = t2
        t = re.sub(r"(?i)\s+FOR\s+(UPDATE|SHARE|NO KEY UPDATE)(\s+OF\s+\w+)?(\s+(NOWAIT|SKIP\s+LOCKED))?\s*$", "", t)
        return t.strip()

    @staticmethod
    def _cast_sub(m):
        ty = m.group(2).lower()
        tmap = {"int": "INTEGER", "int4": "INTEGER", "integer": "INTEGER", "bigint": "INTEGER", "int8": "INTEGER", "smallint": "INTEGER", "text": "TEXT", "varchar": "TEXT",
                "char": "TEXT", "numeric": "NUMERIC", "decimal": "NUMERIC", "float": "REAL", "float8": "REAL", "real": "REAL", "date": "TEXT", "timestamp": "TEXT",
                "timestamptz": "TEXT", "boolean": "INTEGER", "bool": "INTEGER", "regclass": "TEXT", "json": "TEXT", "jsonb": "TEXT"}
        return "CAST(%s AS %s)" % (m.group(1), tmap.get(ty, "TEXT"))

    def _pg_tag(self, sql, changes):
        w = re.sub(r"\s+", " ", code_only(sql, "postgresql")).strip().upper().split(" ")
        if w[0] == "INSERT":
            return "INSERT 0 %d" % changes
        if w[0] in ("UPDATE", "DELETE"):
            return "%s %d" % (w[0], changes)
        if w[0] in ("CREATE", "DROP", "ALTER"):
            skip = {"UNIQUE", "TEMP", "TEMPORARY", "OR", "REPLACE", "MATERIALIZED", "CONCURRENTLY", "IF", "NOT", "EXISTS"}
            obj = [x for x in w[1:] if x not in skip]
            return "%s %s" % (w[0], obj[0] if obj else "")
        if w[0] in ("BEGIN", "START"):
            return "BEGIN"
        return w[0]

    def _run_pg(self, text, stmt):
        raw = text.strip()
        if stmt.meta:
            return self._psql_meta(raw)
        code = re.sub(r"\s+", " ", code_only(raw, "postgresql")).strip()
        up = code.upper()
        w = up.split(" ")
        if not code:
            return self._ok(0, "")
        if re.search(r"(?i)information_schema\.(tables|columns)|pg_tables|pg_indexes|pg_index\b", code):
            self.refresh_catalog()
        if self.locked and re.search(r"(?i)\bpg_stat_statements\b", code) and not re.match(r"(?i)^(CREATE|DROP)\s+EXTENSION", code):
            if not self.con.execute("SELECT 1 FROM pg_catalog.pg_extension WHERE extname='pg_stat_statements'").fetchone():
                raise SqlError('ERROR:  relation "pg_stat_statements" does not exist\nLINE 1: ...')
            if "pg_stat_statements" not in (self.con.execute("SELECT setting FROM pg_catalog.pg_settings WHERE name='shared_preload_libraries'").fetchone()[0] or ""):
                raise SqlError('ERROR:  pg_stat_statements must be loaded via "shared_preload_libraries"')
        if re.search(r"(?i)pg_hba_file_rules", code):
            self._refresh_hba_view()
        self._pg_reject(raw)
        if w[0] == "SHOW":
            name = raw.split(None, 1)[1].strip().rstrip(";") if len(raw.split(None, 1)) > 1 else ""
            if name.lower() == "all":
                rows = [[n, self._pg_show_value(n), d] for n, d in self.con.execute("SELECT name, short FROM (SELECT name, '' AS short FROM pg_catalog.pg_settings ORDER BY name)").fetchall()]
                return self._result(["name", "setting", "description"], rows)
            return self._result([name.lower()], [[self._pg_show_value(name)]])
        if re.match(r"(?i)^SET\s+(LOCAL\s+|SESSION\s+)?(SESSION\s+AUTHORIZATION|ROLE)\b", code):
            return self._pg_roles_cmd(raw, code)
        if w[0] == "SET" and w[1:2] not in (["TRANSACTION"],) and not re.match(r"(?i)^SET\s+(SESSION\s+CHARACTERISTICS|CONSTRAINTS)", code):
            return self._pg_set(raw)
        if w[0] == "SET":
            return self._ok(0, "SET")
        if re.match(r"(?i)^RESET\s+(ROLE|SESSION\s+AUTHORIZATION)\b", code):
            self.role = None
            return self._ok(0, "RESET")
        if w[0] == "RESET":
            name = raw.split(None, 1)[1].strip().rstrip(";").lower()
            self.session_vars.pop(name, None)
            return self._ok(0, "RESET")
        if w[0] == "ALTER" and w[1:2] == ["SYSTEM"]:
            return self._pg_alter_system(raw)
        if w[0] == "EXPLAIN":
            inner = re.sub(r"(?is)^\s*EXPLAIN\s*(\([^)]*\)|(?:ANALYZE|VERBOSE)\s+)*\s*", "", raw)
            return self._explain(self._pg_translate(inner))
        if w[0] in ("VACUUM", "ANALYZE", "ANALYSE"):
            return self._pg_vacuum(raw, w)
        if w[0] == "CREATE" and w[1:2] == ["EXTENSION"]:
            m = re.match(r'(?is)^CREATE\s+EXTENSION\s+(IF\s+NOT\s+EXISTS\s+)?"?([\w-]+)"?', raw)
            ext = m.group(2)
            r = self.con.execute("SELECT default_version FROM pg_catalog.pg_available_extensions WHERE name=?", (ext,)).fetchone()
            if not r:
                raise SqlError('ERROR:  could not open extension control file "/usr/share/postgresql/16/extension/%s.control": No such file or directory' % ext)
            if self.con.execute("SELECT 1 FROM pg_catalog.pg_extension WHERE extname=?", (ext,)).fetchone():
                if m.group(1):
                    self._note('NOTICE:  extension "%s" already exists, skipping' % ext)
                    return self._ok(0, "CREATE EXTENSION")
                raise SqlError('ERROR:  extension "%s" already exists' % ext)
            if ext == "pg_stat_statements" and "pg_stat_statements" not in (self._pg_show_value("shared_preload_libraries")):
                pass
            self.con.execute("INSERT INTO pg_catalog.pg_extension VALUES (?,?)", (ext, r[0]))
            self.con.execute("UPDATE pg_catalog.pg_available_extensions SET installed_version=? WHERE name=?", (r[0], ext))
            return self._ok(0, "CREATE EXTENSION")
        if w[0] == "DROP" and w[1:2] == ["EXTENSION"]:
            m = re.match(r'(?is)^DROP\s+EXTENSION\s+(IF\s+EXISTS\s+)?"?([\w-]+)"?', raw)
            self.con.execute("DELETE FROM pg_catalog.pg_extension WHERE extname=?", (m.group(2),))
            self.con.execute("UPDATE pg_catalog.pg_available_extensions SET installed_version=NULL WHERE name=?", (m.group(2),))
            return self._ok(0, "DROP EXTENSION")
        if re.match(r"(?i)^(CREATE|ALTER|DROP)\s+(ROLE|USER|GROUP)\b|^(GRANT|REVOKE)\b|^ALTER\s+DEFAULT\s+PRIVILEGES\b|^SET\s+(SESSION\s+AUTHORIZATION|ROLE)|^RESET\s+ROLE", code) and not re.match(r"(?i)^(GRANT|REVOKE)\s+.*\bON\s+DATABASE\b", code):
            return self._pg_roles_cmd(raw, code)
        if re.match(r"(?is)^\s*CREATE\s+(?:UNIQUE\s+)?INDEX\s+CONCURRENTLY\b", raw) and self.xact:
            raise SqlError("ERROR:  CREATE INDEX CONCURRENTLY cannot run inside a transaction block")
        if re.match(r"(?is)^\s*(BEGIN|START\s+TRANSACTION)\b", raw):
            self.xact = True
            self.con.execute("BEGIN")
            return self._ok(0, "BEGIN")
        back = re.match(r"(?is)^\s*ROLLBACK(?:\s+(?:WORK|TRANSACTION))?\s+TO(?:\s+SAVEPOINT)?\s+(\w+)", raw)
        if back:  # undo to the savepoint only; the transaction stays open
            self.con.execute("ROLLBACK TO " + back.group(1))
            return self._ok(0, "ROLLBACK")
        if re.match(r"(?is)^\s*(COMMIT|END|ROLLBACK|ABORT)\b", raw):
            self.xact = False
            if self.con.in_transaction:
                self.con.execute("ROLLBACK" if re.match(r"(?is)^\s*(ROLLBACK|ABORT)", raw) else "COMMIT")
            return self._ok(0, "COMMIT" if not re.match(r"(?is)^\s*(ROLLBACK|ABORT)", raw) else "ROLLBACK")
        if re.match(r"(?is)^\s*LOCK\b", raw):
            return self._ok(0, "LOCK TABLE")
        if re.match(r"(?is)^\s*(DO|COPY|CALL)\b", raw):
            raise SqlError("ERROR:  %s is not supported by the stand-in engine (no procedural language, no server-side files)" % w[0])
        if re.search(r"(?i)\bint\d*\[\]|\btext\[\]|\bARRAY\s*\[|@>|<@|&&", code):
            raise SqlError("ERROR:  arrays and containment operators are not supported by the stand-in engine (SQLite has no array or jsonb @> support)")
        sql = self._pg_translate(raw)
        m = re.match(r"(?is)^\s*CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?\"?(\w+)\"?", sql)
        cur = self._exec_one(sql)
        if m:
            self.con.execute("INSERT OR REPLACE INTO __lab.table_owner VALUES (?,?)", (m.group(1), self.role or "postgres"))
            if self.role is None or True:
                for owner, grantee, priv in self.con.execute("SELECT owner, grantee, privilege FROM __lab.default_acl WHERE owner=?", (self.role or "postgres",)).fetchall():
                    self.con.execute("INSERT INTO information_schema.role_table_grants (grantor, grantee, table_name, privilege_type) VALUES (?,?,?,?)", (owner, grantee, m.group(1), priv))
        res = self._cursor_result(cur)
        res["tag"] = self._pg_tag(raw, res.get("changes", 0))
        return res

    def _has_priv(self, role, table, priv):
        if not self.con.execute("SELECT 1 FROM __lab.table_owner WHERE table_name=? AND owner=?", (table, role)).fetchone() is None:
            return True
        seen, todo = set(), [role, "PUBLIC"]
        while todo:
            r = todo.pop()
            if r in seen:
                continue
            seen.add(r)
            if self.con.execute("SELECT 1 FROM information_schema.role_table_grants WHERE grantee=? AND table_name=? AND (privilege_type=? OR privilege_type='ALL')", (r, table, priv)).fetchone():
                return True
            inherit = self.con.execute("SELECT rolinherit FROM pg_catalog.pg_roles WHERE rolname=?", (r,)).fetchone()
            if r == role or (inherit and inherit[0]):
                todo.extend(x[0] for x in self.con.execute("SELECT roleid FROM pg_catalog.pg_auth_members WHERE member=?", (r,)).fetchall())
        return False

    def _pg_set(self, raw):
        m = re.match(r"(?is)^\s*SET\s+(?:(SESSION|LOCAL)\s+)?([A-Za-z_][\w.]*)\s*(?:=|TO)\s*(.+?)\s*;?$", raw)
        if not m:
            raise SqlError('ERROR:  syntax error at or near "%s"' % raw.split(None, 1)[1][:20])
        name, val = m.group(2), m.group(3)
        if val.upper() == "DEFAULT":
            self.session_vars.pop(name.lower(), None)
        else:
            self._set_pg(name, val)
        return self._ok(0, "SET")

    def _pg_alter_system(self, raw):
        if not self._role_is_super():
            raise SqlError("ERROR:  permission denied to set parameter")
        m = re.match(r"(?is)^\s*ALTER\s+SYSTEM\s+SET\s+([A-Za-z_][\w.]*)\s*(?:=|TO)\s*(.+?)\s*;?$", raw)
        if m:
            self._set_pg(m.group(1), m.group(2), persist=True)
            return self._ok(0, "ALTER SYSTEM")
        m = re.match(r"(?is)^\s*ALTER\s+SYSTEM\s+RESET\s+([A-Za-z_][\w.]*)\s*;?$", raw)
        if m:
            self._setting_row(m.group(1))
            self.con.execute("DELETE FROM __lab.pending_conf WHERE name=?", (m.group(1).lower(),))
            return self._ok(0, "ALTER SYSTEM")
        raise SqlError('ERROR:  syntax error at or near "%s"' % raw[12:30])

    def _pg_vacuum(self, raw, w):
        is_analyze = w[0] in ("ANALYZE", "ANALYSE")
        m = re.match(r"(?is)^\s*(VACUUM|ANALYZE|ANALYSE)\s*(\([^)]*\))?\s*(?:(FULL|ANALYZE|ANALYSE|VERBOSE|FREEZE)\s+)*(\w+)?\s*;?$", raw)
        opts = (m.group(2) or "").upper() + " " + raw.upper()
        table = m.group(4) if m and m.group(4) and m.group(4).upper() not in ("FULL", "ANALYZE", "ANALYSE", "VERBOSE", "FREEZE", "VACUUM") else None
        tables = [table] if table else [r[0] for r in self.con.execute("SELECT relname FROM pg_catalog.pg_stat_user_tables").fetchall()]
        if table:
            self._require_table(table)
        xmin_row = self.con.execute("SELECT MIN(backend_xmin) FROM pg_catalog.pg_stat_activity WHERE backend_xmin IS NOT NULL AND pid<>?", (self.pid,)).fetchone()
        oldest = xmin_row[0] if xmin_row else None
        for t in tables:
            row = self.con.execute("SELECT n_dead_tup FROM pg_catalog.pg_stat_user_tables WHERE relname=?", (t,)).fetchone()
            if not is_analyze and row is not None:
                dead = row[0]
                dxid = (self.con.execute("SELECT dead_xid FROM __lab.dead_xid WHERE relname=?", (t,)).fetchone() or [None])[0]
                blocked = oldest is not None and dxid is not None and dxid >= oldest
                if blocked:
                    self._note('INFO:  vacuuming "public.%s"' % t if "VERBOSE" in opts else 'WARNING:  ' + "%d dead row versions cannot be removed yet, oldest xmin: %s" % (dead, oldest))
                    self.con.execute("UPDATE pg_catalog.pg_stat_user_tables SET last_vacuum=datetime('now'), vacuum_count=vacuum_count+1 WHERE relname=?", (t,))
                else:
                    self.con.execute("UPDATE pg_catalog.pg_stat_user_tables SET n_dead_tup=0, last_vacuum=datetime('now'), vacuum_count=vacuum_count+1 WHERE relname=?", (t,))
                    if "VERBOSE" in opts:
                        self._note('INFO:  vacuuming "public.%s"\nINFO:  table "%s": removed %d dead item identifiers' % (t, t, dead))
            if is_analyze or "ANALYZE" in opts:
                live = self._count_rows(t)
                self.con.execute("UPDATE pg_catalog.pg_stat_user_tables SET last_analyze=datetime('now'), analyze_count=analyze_count+1, n_live_tup=CASE WHEN ? THEN ? ELSE n_live_tup END WHERE relname=?", (1 if self._table_exists(t) else 0, live, t))
                self.con.execute("UPDATE pg_catalog.pg_class SET reltuples=?, relpages=? WHERE relname=?", (live, max(1, live // 100), t))
        return self._ok(0, "ANALYZE" if is_analyze else "VACUUM")

    def _table_exists(self, t):
        return bool(self.con.execute("SELECT 1 FROM main.sqlite_master WHERE name=? AND type='table'", (t,)).fetchone())

    def _pg_roles_cmd(self, raw, code):
        c = self.con
        up = code.upper()
        if re.match(r"(?i)^SET\s+(LOCAL\s+|SESSION\s+)?(SESSION\s+AUTHORIZATION|ROLE)\b", code):
            m = re.match(r"(?is)^\s*SET\s+(?:LOCAL\s+|SESSION\s+)?(?:SESSION\s+AUTHORIZATION|ROLE)\s+'?\"?(\w+)\"?'?", raw)
            name = m.group(1)
            if name.upper() == "DEFAULT" or name.upper() == "NONE":
                self.role = None
            else:
                if not c.execute("SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=?", (name,)).fetchone():
                    raise SqlError('ERROR:  role "%s" does not exist' % name)
                self.role = name if name != "postgres" else None
            return self._ok(0, "SET")
        if up.startswith("RESET ROLE"):
            self.role = None
            return self._ok(0, "RESET")
        if not self._role_is_super() and not up.startswith(("GRANT", "REVOKE")):
            raise SqlError("ERROR:  permission denied to %s role" % ("create" if up.startswith("CREATE") else "alter"))
        m = re.match(r'(?is)^(CREATE|ALTER|DROP)\s+(ROLE|USER|GROUP)\s+(IF\s+(?:NOT\s+)?EXISTS\s+)?"?(\w+)"?(.*)$', raw.strip())
        if m:
            verb, kind, ifx, name, opts = m.groups()
            exists = c.execute("SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=?", (name,)).fetchone()
            if verb.upper() == "CREATE":
                if exists:
                    raise SqlError('ERROR:  role "%s" already exists' % name)
                login = 1 if (kind.upper() == "USER" or re.search(r"(?i)\bLOGIN\b", opts)) and not re.search(r"(?i)\bNOLOGIN\b", opts) else 0
                lim = re.search(r"(?i)CONNECTION\s+LIMIT\s+(-?\d+)", opts)
                vu0 = re.search(r"(?i)VALID\s+UNTIL\s+'([^']*)'", opts)
                c.execute("INSERT INTO pg_catalog.pg_roles (rolname, rolsuper, rolcanlogin, rolcreatedb, rolcreaterole, rolconnlimit, rolinherit, rolvaliduntil) VALUES (?,?,?,?,?,?,?,?)",
                          (name, 1 if re.search(r"(?i)\bSUPERUSER\b", opts) and not re.search(r"(?i)\bNOSUPERUSER\b", opts) else 0, login,
                           1 if re.search(r"(?i)\bCREATEDB\b", opts) else 0, 1 if re.search(r"(?i)\bCREATEROLE\b", opts) else 0, int(lim.group(1)) if lim else -1,
                           0 if re.search(r"(?i)\bNOINHERIT\b", opts) else 1, vu0.group(1) if vu0 else None))
                return self._ok(0, "CREATE ROLE")
            if not exists:
                if ifx:
                    self._note('NOTICE:  role "%s" does not exist, skipping' % name)
                    return self._ok(0, "%s ROLE" % verb.upper())
                raise SqlError('ERROR:  role "%s" does not exist' % name)
            if verb.upper() == "DROP":
                owned = c.execute("SELECT COUNT(*) FROM information_schema.role_table_grants WHERE grantee=?", (name,)).fetchone()[0]
                if owned:
                    raise SqlError('ERROR:  role "%s" cannot be dropped because some objects depend on it\nDETAIL:  privileges for table(s) held by the role' % name)
                c.execute("DELETE FROM pg_catalog.pg_roles WHERE rolname=?", (name,))
                c.execute("DELETE FROM pg_catalog.pg_auth_members WHERE roleid=? OR member=?", (name, name))
                return self._ok(0, "DROP ROLE")
            sets = []
            for flag, col, val in (("NOLOGIN", "rolcanlogin", 0), ("LOGIN", "rolcanlogin", 1), ("NOSUPERUSER", "rolsuper", 0), ("SUPERUSER", "rolsuper", 1),
                                   ("NOCREATEDB", "rolcreatedb", 0), ("CREATEDB", "rolcreatedb", 1), ("NOINHERIT", "rolinherit", 0), ("INHERIT", "rolinherit", 1)):
                if re.search(r"(?i)(?<!NO)\b%s\b" % flag if not flag.startswith("NO") else r"(?i)\b%s\b" % flag, opts):
                    sets.append((col, val))
            lim = re.search(r"(?i)CONNECTION\s+LIMIT\s+(-?\d+)", opts)
            if lim:
                sets.append(("rolconnlimit", int(lim.group(1))))
            vu = re.search(r"(?i)VALID\s+UNTIL\s+'([^']*)'", opts)
            if vu:
                c.execute("UPDATE pg_catalog.pg_roles SET rolvaliduntil=? WHERE rolname=?", (vu.group(1), name))
            ms = re.search(r"(?is)\bSET\s+([A-Za-z_][\w.]*)\s*(?:=|TO)\s*(.+?)\s*$", opts)
            mr = re.search(r"(?is)\bRESET\s+([A-Za-z_][\w.]*|ALL)\s*$", opts)
            if ms:
                val = self._normalise_pg_value(ms.group(1), ms.group(2))
                c.execute("DELETE FROM __lab.role_settings WHERE role=? AND name=?", (name, ms.group(1).lower()))
                c.execute("INSERT INTO __lab.role_settings VALUES (?,?,?)", (name, ms.group(1).lower(), val))
            elif mr:
                if mr.group(1).upper() == "ALL":
                    c.execute("DELETE FROM __lab.role_settings WHERE role=?", (name,))
                else:
                    c.execute("DELETE FROM __lab.role_settings WHERE role=? AND name=?", (name, mr.group(1).lower()))
            for col, val in sets:
                c.execute("UPDATE pg_catalog.pg_roles SET %s=? WHERE rolname=?" % col, (val, name))
            return self._ok(0, "ALTER ROLE")
        if up.startswith("ALTER DEFAULT PRIVILEGES"):
            m = re.match(r'(?is)^ALTER\s+DEFAULT\s+PRIVILEGES\s+(?:FOR\s+(?:ROLE|USER)\s+"?(\w+)"?\s+)?(?:IN\s+SCHEMA\s+\w+\s+)?(GRANT|REVOKE)\s+(.+?)\s+ON\s+TABLES\s+(?:TO|FROM)\s+"?(\w+)"?', raw.strip())
            if not m:
                raise SqlError('ERROR:  syntax error at or near "PRIVILEGES"')
            owner = m.group(1) or (self.role or "postgres")
            for p in [x.strip().upper() for x in m.group(3).split(",")]:
                if m.group(2).upper() == "GRANT":
                    c.execute("INSERT INTO __lab.default_acl VALUES (?,?,?)", (owner, m.group(4), p))
                else:
                    c.execute("DELETE FROM __lab.default_acl WHERE owner=? AND grantee=? AND privilege=?", (owner, m.group(4), p))
            return self._ok(0, "ALTER DEFAULT PRIVILEGES")
        m = re.match(r'(?is)^(GRANT|REVOKE)\s+(.+?)\s+ON\s+(?:(TABLE|SCHEMA|ALL\s+TABLES\s+IN\s+SCHEMA|DATABASE|SEQUENCE)\s+)?"?(\w+)"?\s+(?:TO|FROM)\s+(.+?)(\s+WITH\s+GRANT\s+OPTION)?\s*$', raw.strip())
        if m:
            verb, privs, kind, obj, grantees, wgo = m.groups()
            kind = (kind or "TABLE").upper()
            plist = [p.strip().upper() for p in privs.split(",")]
            if "ALL PRIVILEGES" in plist or "ALL" in plist:
                plist = ["SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"] if kind != "SCHEMA" else ["USAGE", "CREATE"]
            for g in [x.strip().strip('"') for x in grantees.split(",")]:
                g = "PUBLIC" if g.upper() == "PUBLIC" else g
                if g != "PUBLIC" and not c.execute("SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=?", (g,)).fetchone():
                    raise SqlError('ERROR:  role "%s" does not exist' % g)
                for p in plist:
                    if kind == "SCHEMA":
                        if verb.upper() == "GRANT":
                            c.execute("INSERT INTO __lab.schema_acl VALUES (?,?,?)", (obj, g, p))
                        else:
                            c.execute("DELETE FROM __lab.schema_acl WHERE schema_name=? AND grantee=? AND privilege=?", (obj, g, p))
                    elif kind.startswith("ALL TABLES"):
                        for (t,) in c.execute("SELECT name FROM main.sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
                            self._table_acl(verb, g, t, p, wgo)
                    elif kind in ("TABLE",):
                        self._require_table(obj)
                        self._table_acl(verb, g, obj, p, wgo)
            return self._ok(0, verb.upper())
        m = re.match(r'(?is)^(GRANT|REVOKE)\s+"?(\w+)"?\s+(?:TO|FROM)\s+"?(\w+)"?', raw.strip())
        if m:
            verb, role, member = m.groups()
            if verb.upper() == "GRANT":
                c.execute("INSERT INTO pg_catalog.pg_auth_members (roleid, member, grantor) VALUES (?,?,'postgres')", (role, member))
            else:
                c.execute("DELETE FROM pg_catalog.pg_auth_members WHERE roleid=? AND member=?", (role, member))
            return self._ok(0, verb.upper() + " ROLE")
        raise SqlError('ERROR:  syntax error at or near "%s"' % raw.split(None, 1)[0])

    def _table_acl(self, verb, grantee, table, priv, wgo):
        c = self.con
        c.execute("DELETE FROM information_schema.role_table_grants WHERE grantee=? AND table_name=? AND privilege_type=?", (grantee, table, priv))
        if verb.upper() == "GRANT":
            c.execute("INSERT INTO information_schema.role_table_grants (grantor, grantee, table_name, privilege_type, is_grantable) VALUES (?,?,?,?,?)",
                      (self.role or "postgres", grantee, table, priv, "YES" if wgo else "NO"))

    # -- psql meta-commands ---------------------------------------------------------------------------------------------
    def _psql_meta(self, cmd):
        w = cmd.split()
        name = w[0]
        arg = w[1] if len(w) > 1 else None
        if name in ("\\x",):
            self.vertical = not self.vertical
            return self._ok(0, None, "Expanded display is %s." % ("on" if self.vertical else "off"))
        if name in ("\\c", "\\connect"):
            db = (w[1] if len(w) > 1 and w[1] != "-" else "lab")
            user = w[2] if len(w) > 2 and w[2] != "-" else (self.role or "postgres")
            host = w[3] if len(w) > 3 and w[3] != "-" else None
            ok, msg = self.connect_check(user, db, host)
            if not ok:
                raise SqlError("connection to server%s failed: %s" % (' at "%s", port 5432' % host if host else " on socket", msg))
            self.role = user if user != "postgres" else None
            self.session_vars = {n: v for n, v in self.con.execute("SELECT name, value FROM __lab.role_settings WHERE role=?", (user,)).fetchall()}
            return self._ok(0, None, 'You are now connected to database "%s" as user "%s".' % (db, user))
        if name == "\\!":
            return self._shell(cmd[2:].strip())
        if name == "\\conninfo":
            return self._ok(0, None, 'You are connected to database "lab" as user "%s" via socket (FixitLab stand-in on SQLite).' % (self.role or "postgres"))
        if name in ("\\dt", "\\dt+"):
            self.refresh_catalog()
            rows = self.con.execute("SELECT 'public', tablename, 'table', tableowner FROM pg_catalog.pg_tables ORDER BY tablename").fetchall()
            return self._result(["Schema", "Name", "Type", "Owner"], rows, title="List of relations")
        if name in ("\\di", "\\di+"):
            self.refresh_catalog()
            rows = self.con.execute("SELECT 'public', indexname, 'index', 'postgres', tablename FROM pg_catalog.pg_indexes ORDER BY indexname").fetchall()
            return self._result(["Schema", "Name", "Type", "Owner", "Table"], rows, title="List of relations")
        if name in ("\\du", "\\du+"):
            rows = []
            for r in self.con.execute("SELECT rolname, rolsuper, rolcanlogin, rolconnlimit FROM pg_catalog.pg_roles ORDER BY rolname").fetchall():
                attrs = [a for a, ok in (("Superuser", r[1]), ("Cannot login", not r[2])) if ok]
                if r[3] >= 0:
                    attrs.append("%d connections" % r[3])
                rows.append([r[0], ", ".join(attrs)])
            return self._result(["Role name", "Attributes"], rows, title="List of roles")
        if name == "\\l":
            return self._result(["Name", "Owner", "Encoding"], [["lab", "postgres", "UTF8"], ["postgres", "postgres", "UTF8"]], title="List of databases")
        if name == "\\dn":
            return self._result(["Name", "Owner"], [["public", "pg_database_owner"]], title="List of schemas")
        if name == "\\dx":
            return self._result(["Name", "Version", "Schema", "Description"], [[r[0], r[1], "pg_catalog", ""] for r in self.con.execute("SELECT extname, extversion FROM pg_catalog.pg_extension").fetchall()], title="List of installed extensions")
        if name in ("\\d", "\\d+") and arg:
            self._require_table(arg)
            rows = [[c[1], (c[2] or "text").lower(), "not null" if c[3] or c[5] else "", c[4] if c[4] is not None else ""] for c in self.con.execute('PRAGMA main.table_info("%s")' % arg).fetchall()]
            return self._result(["Column", "Type", "Nullable", "Default"], rows, title='Table "public.%s"' % arg)
        if name == "\\d":
            return self._psql_meta("\\dt")
        if name == "\\timing" or name == "\\pset" or name == "\\c" or name == "\\connect" or name == "\\set" or name == "\\echo" or name == "\\o":
            return self._ok(0, None, "")
        if name in ("\\q",):
            return self._ok(0, None, "")
        if name == "\\?":
            return self._result(["psql meta-commands supported by the stand-in"], [[c] for c in ("\\dt", "\\di", "\\d NAME", "\\du", "\\l", "\\dn", "\\dx", "\\x", "\\conninfo")])
        raise SqlError("invalid command %s\nTry \\? for help." % name)

    # ------------------------------------------------------------------------------------------------------------------
    # write guard, configuration files, server up/down, connection checks, shell escape
    # ------------------------------------------------------------------------------------------------------------------
    _SYSTEM_DBS = ("information_schema", "performance_schema", "mysql", "sys", "pg_catalog", "__lab", "temp")

    def lock(self):
        """After the lab fixture is applied: the learner may no longer write the server's own state tables directly."""
        self.locked = True

    def _auth(self, action, a1, a2, db, trigger):
        if trigger or self._in_fn:
            return sqlite3.SQLITE_OK
        if self.locked:
            if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
                return self._deny(self._access_msg("ATTACH", a1))
            if action == sqlite3.SQLITE_PRAGMA and str(a1).lower() in ("writable_schema", "foreign_keys") and a2 and str(a1).lower() == "writable_schema":
                return self._deny(self._access_msg("PRAGMA", a1))
            is_sys = db in self._SYSTEM_DBS
            if is_sys and action in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE, sqlite3.SQLITE_DROP_TABLE, sqlite3.SQLITE_ALTER_TABLE,
                                     sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_DROP_TEMP_TRIGGER, sqlite3.SQLITE_DROP_TRIGGER):
                verb = {sqlite3.SQLITE_INSERT: "INSERT", sqlite3.SQLITE_UPDATE: "UPDATE", sqlite3.SQLITE_DELETE: "DELETE"}.get(action, "ALTER")
                return self._deny(self._access_msg(verb, a1))
        if self.dialect == "postgresql" and self._allowed is not None:
            want = {sqlite3.SQLITE_READ: "SELECT", sqlite3.SQLITE_INSERT: "INSERT", sqlite3.SQLITE_UPDATE: "UPDATE", sqlite3.SQLITE_DELETE: "DELETE"}.get(action)
            if want and a1 and db in (None, "main") and not str(a1).startswith("sqlite_") and self._allowed is not None:
                if (a1, want) not in self._allowed:
                    return self._deny("ERROR:  permission denied for table %s" % a1)
        return sqlite3.SQLITE_OK

    def _deny(self, msg):
        self._pending_error = SqlError(msg)
        return sqlite3.SQLITE_DENY

    def _access_msg(self, verb, table):
        if self.dialect == "mysql":
            return "ERROR 1142 (42000): %s command denied to user 'root'@'localhost' for table '%s'" % (verb, table)
        return "ERROR:  permission denied for table %s" % table

    # -- config parsing -------------------------------------------------------------------------------------------------
    def _file_text(self, *names):
        for n in names:
            for k, v in self.files.items():
                if k.rsplit("/", 1)[-1] == n:
                    return v
        return None

    def _cnf_text(self):
        for k, v in self.files.items():
            if k.rsplit("/", 1)[-1].endswith((".cnf", ".ini")):
                return k.rsplit("/", 1)[-1], v
        return None, None

    @staticmethod
    def parse_cnf(text):
        out, section = [], None
        for ln, line in enumerate((text or "").splitlines(), 1):
            s = line.split("#", 1)[0].split(";", 1)[0].strip()
            if not s:
                continue
            m = re.match(r"^\[(.+)\]$", s)
            if m:
                section = m.group(1).strip().lower()
                continue
            if "=" in s:
                k, v = s.split("=", 1)
                out.append((section, k.strip(), v.strip().strip("'\""), ln))
            else:
                out.append((section, s, None, ln))
        return out

    _CNF_IGNORED = ("datadir", "socket", "pid_file", "user", "log_error", "basedir", "tmpdir", "symbolic_links", "mysqlx_bind_address", "log_error_verbosity",
                    "mysqlx", "pid-file", "character_set_client_handshake", "default_authentication_plugin", "secure_file_priv", "lc_messages_dir", "lc_messages")

    def _log(self, line):
        self.log.append(line)

    def _fail_start(self, lines):
        self.down = True
        for ln in lines:
            self._log(ln)
        self.con.execute("DELETE FROM information_schema.processlist") if self.dialect == "mysql" else self.con.execute("DELETE FROM pg_catalog.pg_stat_activity WHERE pid<>?", (self.pid,))

    def _ram(self):
        try:
            return int(self._state("ram_bytes") or 4 * 1024 ** 3)
        except ValueError:
            return 4 * 1024 ** 3

    def _mysql_restart(self):
        """Re-read my.cnf like mysqld does at start. Returns (ok, message). A bad option leaves the server down."""
        name, text = self._cnf_text()
        errs, applied = [], []
        for sect, key, val, ln in self.parse_cnf(text):
            if sect not in ("mysqld", "server"):
                continue
            vname = key.replace("-", "_").lower()
            if vname in self._CNF_IGNORED:
                continue
            row = self.con.execute("SELECT 1 FROM performance_schema.global_variables WHERE VARIABLE_NAME=?", (vname,)).fetchone()
            if not row:
                errs.append("[ERROR] [MY-000067] [Server] unknown variable '%s%s'." % (key, "=" + val if val is not None else ""))
                continue
            meta = self.con.execute("SELECT kind, min_value, max_value FROM __lab.var_meta WHERE name=?", (vname,)).fetchone() or ("str", None, None)
            if val is None or vname == "log_bin":
                val = "ON"
            if vname in ("skip_log_bin", "disable_log_bin"):
                vname, val = "log_bin", "OFF"
            try:
                norm = self._my_norm(val, meta[0])
                if meta[0] in ("int", "size", "num") and meta[1] is not None and float(norm) < meta[1]:
                    errs.append("[ERROR] [MY-000077] [Server] mysqld: Error while setting value '%s' to '%s'" % (val, key)); continue
            except SqlError:
                errs.append("[ERROR] [MY-000077] [Server] mysqld: Error while setting value '%s' to '%s'" % (val, key))
                continue
            applied.append((vname, norm))
        # a restart forgets every plain SET GLOBAL: variables fall back to the defaults, then my.cnf, then SET PERSIST / PERSIST_ONLY values
        defaults = [(n, v) for n, v, d, a, b, k in _MYSQL_VARS]
        have = {n for n, _ in applied}
        applied = [(n, v) for n, v in defaults if n not in have] + applied
        for pname, pval in self.con.execute("SELECT name, value FROM __lab.pending_restart").fetchall():
            applied.append((pname[len("persisted:"):] if pname.startswith("persisted:") else pname, pval))
        if errs:
            self._fail_start(["[System] [MY-010116] [Server] /usr/sbin/mysqld (mysqld %s) starting as process 1042" % MYSQL_VERSION] + errs +
                             ["[ERROR] [MY-010119] [Server] Aborting", "[System] [MY-010910] [Server] /usr/sbin/mysqld: Shutdown complete"])
            return False, ("Job for mysql.service failed because the control process exited with error code.\nSee \"systemctl status mysql.service\" and \"journalctl -xeu mysql.service\" for details.")
        vals = dict(applied)
        bp = int(float(vals.get("innodb_buffer_pool_size", self.con.execute("SELECT VARIABLE_VALUE FROM performance_schema.global_variables WHERE VARIABLE_NAME='innodb_buffer_pool_size'").fetchone()[0])))
        if bp > 0.9 * self._ram():
            self._fail_start(["[System] [MY-010116] [Server] /usr/sbin/mysqld (mysqld %s) starting as process 1042" % MYSQL_VERSION,
                              "[ERROR] [MY-012956] [InnoDB] Cannot allocate memory for the buffer pool", "[ERROR] [MY-012930] [InnoDB] Plugin initialization aborted with error Generic error",
                              "[ERROR] [MY-010119] [Server] Aborting"])
            return False, "Job for mysql.service failed because the control process exited with error code."
        for n, v in applied:
            self.con.execute("UPDATE performance_schema.global_variables SET VARIABLE_VALUE=? WHERE VARIABLE_NAME=?", (v, n))
        self.con.execute("DELETE FROM __lab.pending_restart WHERE name NOT LIKE 'persisted:%'")
        self.con.execute("DELETE FROM information_schema.processlist WHERE ID<>1")
        self.down = None
        self._log("[System] [MY-010931] [Server] /usr/sbin/mysqld: ready for connections. Version: '%s'  socket: '/var/run/mysqld/mysqld.sock'  port: 3306" % MYSQL_VERSION)
        return True, ""

    def _pg_load_conf(self, startup):
        """Parse postgresql.conf (+ ALTER SYSTEM values). Returns (changes, errors)."""
        text = self._file_text("postgresql.conf")
        errs, changes = [], {}
        if text is not None:
            for ln, line in enumerate(text.splitlines(), 1):
                s = line.split("#", 1)[0].strip()
                if not s:
                    continue
                m = re.match(r"^([A-Za-z_][\w.]*)\s*(?:=|\s)\s*(.+)$", s)
                if not m:
                    errs.append('syntax error in file "/etc/postgresql/16/main/postgresql.conf" line %d, near token "%s"' % (ln, s[:20])); continue
                name, val = m.group(1).lower(), m.group(2).strip()
                if not self.con.execute("SELECT 1 FROM pg_catalog.pg_settings WHERE name=?", (name,)).fetchone():
                    errs.append('unrecognized configuration parameter "%s" in file "/etc/postgresql/16/main/postgresql.conf" line %d' % (name, ln)); continue
                try:
                    changes[name] = self._normalise_pg_value(name, val)
                except SqlError as exc:
                    errs.append('%s in file "/etc/postgresql/16/main/postgresql.conf" line %d' % (exc.message.replace("ERROR:  ", "").split("\n")[0], ln))
        for name, val in self.con.execute("SELECT name, value FROM __lab.pending_conf").fetchall():
            changes[name] = val
        return changes, errs

    def _pg_validate_start(self, vals):
        def g(n):
            return vals.get(n, self.con.execute("SELECT setting FROM pg_catalog.pg_settings WHERE name=?", (n,)).fetchone()[0])
        fatal = []
        if g("wal_level") == "minimal" and int(g("max_wal_senders")) > 0:
            fatal.append('FATAL:  WAL streaming (max_wal_senders > 0) requires "wal_level" to be "replica" or "logical"')
        if g("wal_level") == "minimal" and g("archive_mode") != "off":
            fatal.append('FATAL:  WAL archival cannot be enabled when "wal_level" is "minimal"')
        if int(float(g("shared_buffers"))) * 8192 > 0.75 * self._ram():
            fatal.append("FATAL:  could not map anonymous shared memory: Cannot allocate memory\nHINT:  This error usually means that PostgreSQL's request for a shared memory segment exceeded available memory, swap space, or huge pages.")
        if int(g("max_connections")) <= int(g("superuser_reserved_connections")):
            fatal.append('FATAL:  "max_connections" must be greater than "superuser_reserved_connections"')
        return fatal

    def _pg_restart(self):
        changes, errs = self._pg_load_conf(True)
        if errs:
            self._fail_start(["LOG:  starting PostgreSQL 16.2", "FATAL:  " + errs[0], "LOG:  database system is shut down"])
            return False, "Job for postgresql@16-main.service failed because the service did not take the steps required by its unit configuration."
        fatal = self._pg_validate_start(changes)
        if fatal:
            self._fail_start(["LOG:  starting PostgreSQL 16.2"] + fatal + ["LOG:  database system is shut down"])
            return False, "Job for postgresql@16-main.service failed because the service did not take the steps required by its unit configuration."
        for n, v in changes.items():
            self.con.execute("UPDATE pg_catalog.pg_settings SET setting=?, source='configuration file', pending_restart=0 WHERE name=?", (v, n))
        self.con.execute("DELETE FROM pg_catalog.pg_stat_activity WHERE pid<>?", (self.pid,))
        self.con.execute("DELETE FROM pg_catalog.pg_locks")
        self._set_state("restart_count", int(self._state("restart_count") or 0) + 1)
        self._load_hba(True)
        self.down = None
        self._log("LOG:  database system is ready to accept connections")
        return True, ""

    def _pg_reload(self):
        changes, errs = self._pg_load_conf(False)
        for e in errs:
            self._log("LOG:  " + e)
            self._note("LOG:  " + e)
        for name, val in changes.items():
            ctx = self.con.execute("SELECT context FROM pg_catalog.pg_settings WHERE name=?", (name,)).fetchone()[0]
            cur = self.con.execute("SELECT setting FROM pg_catalog.pg_settings WHERE name=?", (name,)).fetchone()[0]
            if ctx == "postmaster":
                if val != cur:
                    self.con.execute("UPDATE pg_catalog.pg_settings SET pending_restart=1 WHERE name=?", (name,))
                    self._log('LOG:  parameter "%s" cannot be changed without restarting the server' % name)
            else:
                self.con.execute("UPDATE pg_catalog.pg_settings SET setting=?, source='configuration file', pending_restart=0 WHERE name=?", (val, name))
        self._load_hba(False)
        self._log("LOG:  received SIGHUP, reloading configuration files")
        return 1 if not errs else 0

    @staticmethod
    def parse_hba(text):
        rules = []
        for ln, line in enumerate((text or "").splitlines(), 1):
            s = line.split("#", 1)[0].strip()
            if not s:
                continue
            f = s.split()
            err = None
            typ = f[0].lower()
            if typ == "local":
                if len(f) < 4:
                    err = "end-of-line before authentication method"
                db, user, addr, method, opts = (f + [None] * 4)[1], (f + [None] * 4)[2], None, (f + [None] * 4)[3], " ".join(f[4:]) or None
            elif typ in ("host", "hostssl", "hostnossl", "hostgssenc", "hostnogssenc"):
                if len(f) < 5:
                    err = "end-of-line before authentication method"
                    db, user, addr, method, opts = (f + [None] * 5)[1], (f + [None] * 5)[2], (f + [None] * 5)[3], None, None
                else:
                    db, user, addr, method, opts = f[1], f[2], f[3], f[4], " ".join(f[5:]) or None
                    if len(f) >= 6 and re.match(r"^\d+\.\d+\.\d+\.\d+$", f[4]) and "/" not in f[3]:
                        addr, method, opts = "%s/%s" % (f[3], f[4]), f[5], " ".join(f[6:]) or None
            else:
                err = 'invalid connection type "%s"' % f[0]
                db = user = addr = method = opts = None
            if not err and method not in ("trust", "reject", "md5", "scram-sha-256", "password", "peer", "ident", "gss", "sspi", "pam", "ldap", "cert", "radius", "bsd"):
                err = 'invalid authentication method "%s"' % method
            rules.append((ln, typ, db, user, addr, method, opts, err))
        return rules

    def _load_hba(self, startup):
        text = self._file_text("pg_hba.conf")
        if text is None:
            return
        rules = self.parse_hba(text)
        if any(r[7] for r in rules):
            for r in rules:
                if r[7]:
                    self._log('LOG:  invalid line %d in "pg_hba.conf": %s' % (r[0], r[7]))
            self._log("LOG:  pg_hba.conf was not reloaded")
            self._note("LOG:  pg_hba.conf was not reloaded")
            return
        self.hba_active = [r for r in rules]

    def _refresh_hba_view(self):
        self.con.execute("DELETE FROM pg_catalog.pg_hba_file_rules")
        text = self._file_text("pg_hba.conf")
        if text is not None:
            for ln, typ, db, user, addr, method, opts, err in self.parse_hba(text):
                self.con.execute("INSERT INTO pg_catalog.pg_hba_file_rules VALUES (?,?,?,?,?,?,?,?)", (ln, typ, db, user, addr, method, opts, err))

    @staticmethod
    def _ip_in(ip, cidr):
        import ipaddress
        try:
            return ipaddress.ip_address(ip) in ipaddress.ip_network(cidr, strict=False)
        except ValueError:
            return False

    def connect_check(self, user, database=None, host=None):
        """Would a connection be accepted? PostgreSQL: pg_hba.conf (as loaded at the last reload/start), role and slot limits. MySQL: account host matching.
        Returns (True, '') or (False, '<the error psql / mysql prints>')."""
        if self.down:
            return False, self._down_message()
        if self.dialect == "postgresql":
            matched_method = None
            host = host or ""
            local = host in ("", "local", "localhost-socket")
            for ln, typ, db, usr, addr, method, opts, err in self.hba_active:
                if local and typ != "local" or (not local and typ == "local") or (typ == "hostssl"):
                    continue
                if db and db != "all" and not (db == "sameuser" and database == user) and database not in db.split(","):
                    continue
                if usr != "all" and user not in (usr or "").split(",") and not (usr or "").startswith("+"):
                    continue
                if not local and addr and addr not in ("all",) and not self._ip_in(host, addr) and not (addr in ("samehost", "samenet") and host.startswith("127.")):
                    continue
                if method == "reject":
                    return False, 'FATAL:  pg_hba.conf rejects connection for host "%s", user "%s", database "%s", no encryption' % (host, user, database)
                matched_method = method
                break
            else:
                return False, 'FATAL:  no pg_hba.conf entry for host "%s", user "%s", database "%s", no encryption' % (host or "[local]", user, database)
            row = self.con.execute("SELECT rolcanlogin, rolconnlimit, rolsuper, rolvaliduntil FROM pg_catalog.pg_roles WHERE rolname=?", (user,)).fetchone()
            if not row:
                return False, 'FATAL:  password authentication failed for user "%s"' % user
            if row[3] and str(row[3]).lower() != "infinity" and matched_method not in ("trust", "peer") and str(row[3])[:19] < _utcnow().strftime("%Y-%m-%d %H:%M:%S"):
                return False, 'FATAL:  password authentication failed for user "%s"' % user
            if not row[0]:
                return False, 'FATAL:  role "%s" is not permitted to log in' % user
            n_user = self.con.execute("SELECT COUNT(*) FROM pg_catalog.pg_stat_activity WHERE usename=?", (user,)).fetchone()[0]
            if row[1] >= 0 and n_user >= row[1]:
                return False, 'FATAL:  too many connections for role "%s"' % user
            n_all = self.con.execute("SELECT COUNT(*) FROM pg_catalog.pg_stat_activity").fetchone()[0]
            mx = int(self.con.execute("SELECT setting FROM pg_catalog.pg_settings WHERE name='max_connections'").fetchone()[0])
            rs = int(self.con.execute("SELECT setting FROM pg_catalog.pg_settings WHERE name='superuser_reserved_connections'").fetchone()[0])
            if n_all >= mx:
                return False, "FATAL:  sorry, too many clients already"
            if not row[2] and n_all >= mx - rs:
                return False, "FATAL:  remaining connection slots are reserved for non-replication superuser connections"
            return True, ""
        # MySQL
        host = host or "localhost"
        accounts = self.con.execute("SELECT Host, User, account_locked, password_expired, max_user_connections FROM mysql.user WHERE User=? OR User=''", (user,)).fetchall()

        def specificity(h):
            if h == "%":
                return (2, 0)
            return (0 if "%" not in h and "_" not in h else 1, -len(re.sub(r"[%_]", "", h)))

        def matches(h):
            if h == "%":
                return True
            if "/" in h:
                a, _, mask = h.partition("/")
                try:
                    import ipaddress
                    return ipaddress.ip_address(host) in ipaddress.ip_network("%s/%s" % (a, mask), strict=False)
                except ValueError:
                    return False
            rx = "^" + re.escape(h).replace("%", ".*").replace("_", ".") + "$"
            return bool(re.match(rx, host, re.I))
        for h, u, locked, expired, maxu in sorted(accounts, key=lambda a: (specificity(a[0]), a[1] == "")):
            if not matches(h):
                continue
            if locked == "Y":
                return False, "ERROR 3118 (HY000): Access denied for user '%s'@'%s'. Account is locked." % (user, host)
            n_user = self.con.execute("SELECT COUNT(*) FROM information_schema.processlist WHERE USER=?", (user,)).fetchone()[0]
            if maxu and n_user >= maxu:
                return False, "ERROR 1226 (42000): User '%s' has exceeded the 'max_user_connections' resource (current value: %d)" % (user, maxu)
            total = self.con.execute("SELECT COUNT(*) FROM information_schema.processlist").fetchone()[0]
            mx = int(self.con.execute("SELECT VARIABLE_VALUE FROM performance_schema.global_variables WHERE VARIABLE_NAME='max_connections'").fetchone()[0])
            is_super = bool(self.con.execute("SELECT 1 FROM mysql.privs WHERE user=? AND level='global' AND privilege IN ('ALL PRIVILEGES','SUPER','CONNECTION_ADMIN')", (user,)).fetchone())
            if total >= mx and not is_super:
                return False, "ERROR 1040 (HY000): Too many connections"
            return True, "%s@%s matched account '%s'@'%s'%s" % (user, host, u, h, " (password expired: only ALTER USER is allowed)" if expired == "Y" else "")
        return False, "ERROR 1045 (28000): Access denied for user '%s'@'%s' (using password: YES)" % (user, host)

    def _down_message(self):
        if self.dialect == "mysql":
            return "ERROR 2002 (HY000): Can't connect to local MySQL server through socket '/var/run/mysqld/mysqld.sock' (2)"
        return ('psql: error: connection to server on socket "/var/run/postgresql/.s.PGSQL.5432" failed: No such file or directory\n'
                '\tIs the server running locally and accepting connections on that socket?')

    # -- shell escape (mysql: \! cmd / system cmd, psql: \! cmd) ------------------------------------------------------------
    _LOGS = {"mysql": "/var/log/mysql/error.log", "postgresql": "/var/log/postgresql/postgresql-16-main.log"}

    def _shell(self, cmd):
        import shlex
        try:
            av = shlex.split(cmd)
        except ValueError:
            return self._shell_out("bash: syntax error: unterminated quoted string")
        if not av:
            return self._shell_out("")
        c = av[0]
        svc = {"mysql": "mysql", "mysqld": "mysql", "mariadb": "mysql", "postgresql": "postgresql", "postgresql@16-main": "postgresql"}
        if c == "sudo" and len(av) > 1:
            return self._shell(" ".join(shlex.quote(a) for a in av[1:]))
        if c == "systemctl" and len(av) >= 3:
            verb, name = av[1], av[2].replace(".service", "")
            if svc.get(name) != self.dialect:
                return self._shell_out("Failed to %s %s.service: Unit %s.service not found." % (verb, name, name))
            if verb in ("restart", "start"):
                ok, msg = self._mysql_restart() if self.dialect == "mysql" else self._pg_restart()
                return self._shell_out(msg)
            if verb == "stop":
                self.down = True
                self._log("Shutdown complete")
                return self._shell_out("")
            if verb in ("reload",):
                if self.down:
                    return self._shell_out("Job for %s.service failed: service is not running" % name)
                if self.dialect == "postgresql":
                    self._pg_reload()
                return self._shell_out("")
            if verb in ("is-active", "status"):
                state = "inactive" if self.down else "active"
                if verb == "is-active":
                    return self._shell_out(state)
                return self._shell_out("%s.service - %s Server\n     Active: %s (%s)\n     (see: tail %s)" % (name, "MySQL Community" if self.dialect == "mysql" else "PostgreSQL Cluster 16-main",
                                                                    "active (running)" if not self.down else "failed (Result: exit-code)", "running" if not self.down else "failed", self._LOGS[self.dialect]))
        if c == "pg_ctl" and self.dialect == "postgresql" and len(av) > 1:
            if av[1] in ("restart", "start"):
                ok, msg = self._pg_restart()
                return self._shell_out("waiting for server to start.... done\nserver started" if ok else "pg_ctl: could not start server\nExamine the log output.")
            if av[1] == "reload":
                self._pg_reload() if not self.down else None
                return self._shell_out("server signaled" if not self.down else "pg_ctl: PID file does not exist\nIs server running?")
            if av[1] == "status":
                return self._shell_out("pg_ctl: server is running (PID: 1042)" if not self.down else "pg_ctl: no server running")
        if c == "mysqladmin" and self.dialect == "mysql":
            if "ping" in av:
                return self._shell_out("mysqld is alive" if not self.down else "mysqladmin: connect to server at 'localhost' failed\nerror: 'Can't connect to local MySQL server through socket '/var/run/mysqld/mysqld.sock' (2)'")
        if c in ("tail", "cat", "head") and len(av) > 1:
            target = av[-1]
            base = target.rsplit("/", 1)[-1]
            if base in ("error.log", "postgresql-16-main.log", "mysqld.log"):
                n = 20
                if "-n" in av:
                    try:
                        n = int(av[av.index("-n") + 1])
                    except (ValueError, IndexError):
                        pass
                lines = self.log[-n:] if c == "tail" else self.log[:n]
                return self._shell_out("\n".join(lines))
            text = self._file_text(base)
            if text is not None:
                return self._shell_out(text.rstrip("\n"))
            return self._shell_out("%s: %s: No such file or directory" % (c, target))
        if c == "mysql" and self.dialect == "mysql":
            return self._cli_connect(av[1:])
        if c == "psql" and self.dialect == "postgresql":
            return self._cli_connect(av[1:])
        if c in ("whoami",):
            return self._shell_out("root")
        if c in ("hostname",):
            return self._shell_out("lab-primary")
        return self._shell_out("bash: %s: command not found" % c)

    def _shell_out(self, text):
        return {"changes": 0, "tag": None, "output": text, "shell": True}

    def _cli_connect(self, av):
        user, host, db, sql = ("root" if self.dialect == "mysql" else "postgres"), None, "lab", None
        i = 0
        while i < len(av):
            a = av[i]
            if a in ("-u", "-U", "--user", "--username") and i + 1 < len(av):
                user = av[i + 1]; i += 2
            elif a in ("-h", "-H", "--host") and i + 1 < len(av):
                host = av[i + 1]; i += 2
            elif a in ("-d", "--dbname") and i + 1 < len(av):
                db = av[i + 1]; i += 2
            elif a in ("-e", "-c", "--execute", "--command") and i + 1 < len(av):
                sql = av[i + 1]; i += 2
            elif a.startswith("-u") and len(a) > 2:
                user = a[2:]; i += 1
            elif a.startswith("-p") or a.startswith("--password"):
                i += 1
            else:
                i += 1
        ok, msg = self.connect_check(user, db, host)
        if not ok:
            return self._shell_out(msg)
        if sql is None:
            return self._shell_out("(connected as %s%s: %s)" % (user, "@" + host if host else "", msg or "ok") + "\n(interactive sessions are not available here: use -e / -c with a statement)")
        saved = self.role
        try:
            if self.dialect == "postgresql":
                self.role = user if user != "postgres" else None
            res = self.execute(Stmt(sql))
        except SqlError as exc:
            return self._shell_out(exc.message)
        finally:
            self.role = saved
        res = dict(res)
        res["connected_as"] = user
        return res


# ----------------------------------------------------------------------------------------------------------------------
# convenience for the harnesses
# ----------------------------------------------------------------------------------------------------------------------
def run_script(con, src, dialect, stop_on_error=True):
    """Apply a whole script statement by statement. Returns (engine, results, error_message_or_None)."""
    eng = Engine(con, dialect)
    results, err = [], None
    for st in split_statements(src, dialect):
        try:
            results.append((st, eng.execute(st), None))
        except SqlError as exc:
            results.append((st, None, exc.message))
            err = exc.message
            if stop_on_error:
                break
    return eng, results, err
