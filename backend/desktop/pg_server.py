"""The optional PostgreSQL server: started when the console is first used, stopped when idle and on quit.

It listens on loopback only, on a free port, with a random superuser password kept in the data folder. Learner SQL
runs as a second role that is not a superuser (no server files, no programs), each console session in its own
database, with server-side limits on run time and temporary files.
"""
from __future__ import annotations

import logging
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import components
from .self_update import _clean_env

logger = logging.getLogger(__name__)

IDLE_SECONDS = 5 * 60
STATEMENT_SECONDS = 5
_ADMIN, _LEARNER = "fixitlab_admin", "learner"
_lock = threading.RLock()
_state: dict = {}  # port, password, learner_password, used


class Unavailable(RuntimeError):
    pass


def _home() -> Path:
    return components.root() / "postgres" / "cache"


def _tool(name: str) -> str:
    installed = components.folder("postgres")
    if installed is None:
        raise Unavailable("PostgreSQL is an optional download. Get it under Settings, Optional components.")
    return str(installed / "bin" / (f"{name}.exe" if sys.platform == "win32" else name))


def _call(argv: list[str], timeout: int = 90) -> int:
    # Output goes nowhere: on Windows the server inherits pipes, and waiting for them to close would never end.
    return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          env={**_clean_env(), "LC_ALL": "C"}, timeout=timeout).returncode  # noqa: S603


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _secret(name: str) -> str:
    path = _home() / name
    if not path.is_file():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(secrets.token_urlsafe(24))
    return path.read_text().strip()


def _connect(database: str, user: str, password: str, timeout: int = 15):
    import pg8000.native

    return pg8000.native.Connection(user, host="127.0.0.1", port=_state["port"], database=database,
                                    password=password, timeout=timeout)


def _admin(sql: str, database: str = "postgres") -> list:
    con = _connect(database, _ADMIN, _state["password"])
    try:
        return con.run(sql)
    finally:
        con.close()


def start() -> None:
    with _lock:
        if _state:
            _state["used"] = time.monotonic()
            return
        pg_ctl, initdb = _tool("pg_ctl"), _tool("initdb")
        home = _home()
        home.mkdir(parents=True, exist_ok=True)
        data = home / "data"
        password = _secret("admin.pw")
        if not (data / "PG_VERSION").is_file():
            if _call([initdb, "-D", str(data), "-U", _ADMIN, f"--pwfile={home / 'admin.pw'}",
                      "--auth=scram-sha-256", "-E", "UTF8", "--no-locale"], 180) != 0:
                raise Unavailable("PostgreSQL could not create its data folder. It does not run as an "
                                  "administrator or root account.")
        elif (data / "postmaster.pid").is_file():
            _call([pg_ctl, "-D", str(data), "-m", "immediate", "stop"])  # left by an app that was killed
        port = _free_port()
        (data / "postgresql.auto.conf").write_text(
            f"listen_addresses = '127.0.0.1'\nport = {port}\nunix_socket_directories = ''\n"
            "max_connections = 10\nshared_buffers = '32MB'\ntemp_file_limit = '100MB'\nmax_wal_size = '128MB'\n"
            "min_wal_size = '32MB'\nfsync = off\n")
        if _call([pg_ctl, "-D", str(data), "-l", str(home / "server.log"), "-w", "-t", "60", "start"]) != 0:
            raise Unavailable("PostgreSQL did not start. Its log is in the data folder under components/postgres.")
        _state.update(port=port, password=password, learner_password=_secret("learner.pw"), used=time.monotonic())
        try:
            if not _admin(f"SELECT 1 FROM pg_roles WHERE rolname = '{_LEARNER}'"):
                _admin(f"CREATE ROLE {_LEARNER} LOGIN PASSWORD '{_state['learner_password']}'")
            _admin(f"ALTER ROLE {_LEARNER} SET statement_timeout = '{STATEMENT_SECONDS}s'")
            # Console databases of an earlier run.
            for (name,) in _admin("SELECT datname FROM pg_database WHERE datname LIKE 'console\\_%'"):
                _admin(f"DROP DATABASE {name} WITH (FORCE)")
        except Exception:
            stop()
            raise


def stop() -> None:
    with _lock:
        _state.clear()
        installed = components.folder("postgres")
        data = _home() / "data"
        if installed is None or not (data / "postmaster.pid").is_file():
            return
        _call([_tool("pg_ctl"), "-D", str(data), "-m", "fast", "-w", "-t", "30", "stop"])


def stop_if_idle() -> bool:
    with _lock:
        if not _state or time.monotonic() - _state["used"] < IDLE_SECONDS:
            return False
        stop()
        return True


def new_database() -> str:
    with _lock:
        start()
        name = f"console_{secrets.token_hex(8)}"
        _admin(f"CREATE DATABASE {name} OWNER {_LEARNER}")
        _admin(f"REVOKE CONNECT ON DATABASE {name} FROM PUBLIC")
        return name


def drop(name: str) -> None:
    with _lock:
        if not _state:
            return  # removed when the server next starts
        try:
            _admin(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        except Exception:  # noqa: BLE001 - tidied at the next start
            logger.warning("could not drop %s", name, exc_info=True)


def _readable(value):
    return value if value is None or isinstance(value, (str, int, float, bool)) else str(value)


def run(database: str, statements: list[str], max_rows: int) -> dict:
    """Run the statements; the last one that returns rows is shown."""
    import pg8000.exceptions

    with _lock:
        start()
        if not _admin(f"SELECT 1 FROM pg_database WHERE datname = '{database}'"):
            _admin(f"CREATE DATABASE {database} OWNER {_LEARNER}")  # the server was stopped while idle
            _admin(f"REVOKE CONNECT ON DATABASE {database} FROM PUBLIC")
    columns, rows, truncated, affected = [], [], False, 0
    con = None
    try:
        con = _connect(database, _LEARNER, _state["learner_password"], timeout=STATEMENT_SECONDS + 5)
        single = len(statements) == 1
        for index, statement in enumerate(statements):
            words = statement.split(None, 1)
            if single and words and words[0].lower() in ("select", "with", "values", "table"):
                # Through a cursor, so a huge result is never pulled into the app's memory.
                con.run("BEGIN")
                con.run(f"DECLARE fx_{index} CURSOR FOR {statement}")
                found = con.run(f"FETCH {max_rows + 1} FROM fx_{index}")
            else:
                found = con.run(statement)
            if con.columns:
                columns = [c["name"] for c in con.columns]
                truncated = len(found) > max_rows
                rows = [[_readable(v) for v in r] for r in found[:max_rows]]
            else:
                columns, rows, truncated = [], [], False
                affected = max(con.row_count, 0) or affected
        if single:
            con.run("COMMIT")
    except (pg8000.exceptions.DatabaseError, pg8000.exceptions.InterfaceError, OSError, MemoryError) as exc:
        detail = exc.args[0] if exc.args and isinstance(exc.args[0], dict) else None
        message = f"{detail.get('S', 'ERROR')}: {detail.get('M', '')}" if detail else f"{type(exc).__name__}: {exc}"
        return {"ok": False, "error": message, "rows": [], "columns": []}
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:  # noqa: BLE001 - the connection is already broken
                pass
    message = "" if columns else (f"OK — {affected} row(s) affected." if affected else "OK.")
    return {"ok": True, "columns": columns, "rows": rows, "rowcount": len(rows), "truncated": truncated,
            "message": message}
