"""Confine learner SQL inside SQLite, on every operating system.

A learner's SQL is data for SQLite, not a program, so SQLite itself can be the boundary:

* an authorizer refuses everything that reaches outside the database: ATTACH of a named file (which is also how
  VACUUM INTO writes one), extension loading, and the pragmas that move temporary files or lift limits;
* memory is capped by SQLite's heap limit and string length limit, and for the one-shot grading process also by the
  operating system (Windows job object, address-space limit on Linux, a watchdog on the peak size);
* time is capped by a progress handler (playground) or by killing the grading process.

``confine_process`` is for the throwaway child that grades or runs a lab: the harness embeds this file's source in it
(see apps/labs/code_exec.py), so it must stay stdlib-only and self-contained. ``connect_playground`` and
``confine`` are for connections inside the app's own process.
"""
import contextlib
import os
import sqlite3
import sys
import threading
import time

_HEAP_BYTES = 256 * 1024 * 1024          # one grading or Run process
_SHARED_HEAP_BYTES = 512 * 1024 * 1024   # the app's own process (the limit covers all its SQLite connections)
_PROCESS_BYTES = 768 * 1024 * 1024
_MAX_LENGTH = 16 * 1024 * 1024           # longest string or blob
_MAX_PLAYGROUND_PAGES = 4096             # 16 MB of tables per playground session
_WATCHDOG_SECONDS = 90                   # outlives every caller's timeout; ends a child whose parent has gone

# Refused when given a value: they change where files go, or raise the limits set here.
_LOCKED_PRAGMAS = frozenset({
    "temp_store", "temp_store_directory", "data_store_directory", "lock_proxy_file", "hard_heap_limit",
    "soft_heap_limit", "mmap_size", "writable_schema", "max_page_count", "page_size", "threads",
})
_VIRTUAL_TABLES = frozenset({"fts3", "fts4", "fts4aux", "fts5", "fts5vocab", "rtree", "rtree_i32", "geopoly"})
_FUNCTIONS_REFUSED = frozenset({"load_extension", "fts3_tokenizer"})


def authorize(action, arg1, arg2, db_name, trigger, attachable=("", ":memory:")):
    """The sqlite3 authorizer every learner connection has. ``None`` as a file name means it was computed: refused."""
    if action == sqlite3.SQLITE_ATTACH:
        # "" and ":memory:" are private throwaway databases (VACUUM attaches "" itself).
        return sqlite3.SQLITE_OK if arg1 in attachable else sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_PRAGMA and arg2 is not None and str(arg1).lower() in _LOCKED_PRAGMAS:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_FUNCTION and str(arg2).lower() in _FUNCTIONS_REFUSED:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_CREATE_VTABLE and str(arg2).lower() not in _VIRTUAL_TABLES:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _limit_connection(con, max_length):
    if hasattr(con, "setlimit"):  # Python 3.11+
        con.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, max_length)
        con.setlimit(sqlite3.SQLITE_LIMIT_LIKE_PATTERN_LENGTH, 200)
        con.setlimit(sqlite3.SQLITE_LIMIT_WORKER_THREADS, 0)
    if hasattr(con, "setconfig"):  # Python 3.12+
        con.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)


class GuardedConnection(sqlite3.Connection):
    """A connection that keeps the authorizer above, also when code installs its own on top (the dialect layer)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _limit_connection(self, _MAX_LENGTH)
        super().execute("PRAGMA temp_store=2")  # sorting and temporary tables stay in capped memory
        super().set_authorizer(authorize)

    def set_authorizer(self, inner):
        if inner is None:
            return super().set_authorizer(authorize)

        def both(*args):
            return inner(*args) if authorize(*args) == sqlite3.SQLITE_OK else sqlite3.SQLITE_DENY

        return super().set_authorizer(both)


def _cap_heap(limit):
    con = sqlite3.Connection(":memory:")
    try:
        con.execute("PRAGMA hard_heap_limit=%d" % limit)  # process-wide, and SQLite only ever lowers it
    finally:
        con.close()


def _windows_job_limit(limit):
    """Put this process in a job object: capped memory and no child processes. Raises if Windows refuses."""
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    info = Extended()
    info.Basic.LimitFlags = 0x100 | 0x8  # JOB_OBJECT_LIMIT_PROCESS_MEMORY | JOB_OBJECT_LIMIT_ACTIVE_PROCESS
    info.Basic.ActiveProcessLimit = 1
    info.ProcessMemoryLimit = limit
    job = kernel.CreateJobObjectW(None, None)
    if not (job and kernel.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
            and kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess())):
        raise OSError("could not limit the SQL process (error %d)" % ctypes.get_last_error())


def _peak_bytes():
    """The most memory this program has held, or 0 where that is not known (Windows: the job object limits it)."""
    try:
        # Linux's ru_maxrss survives exec, so it starts at the size of the app that started this child. VmHWM does not.
        with open("/proc/self/status", "rb") as status:
            for line in status:
                if line.startswith(b"VmHWM:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    try:
        import resource
    except ImportError:
        return 0
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)


def _watchdog():
    end = time.monotonic() + _WATCHDOG_SECONDS
    while time.monotonic() < end:
        if _peak_bytes() > _PROCESS_BYTES:
            sys.stderr.write("The SQL used too much memory and was stopped.\n")
            sys.stderr.flush()
            break
        time.sleep(0.02)
    os._exit(70)


def confine_process():
    """Limit this whole process and every connection it opens from now on. For the grading/Run child only."""
    if os.name == "nt":
        _windows_job_limit(_PROCESS_BYTES)
    _cap_heap(_HEAP_BYTES)
    threading.Thread(target=_watchdog, daemon=True).start()
    plain_connect = sqlite3.connect

    def connect(*args, **kwargs):
        kwargs["factory"] = GuardedConnection
        return plain_connect(*args, **kwargs)

    sqlite3.connect = connect


def _playground_authorizer(attachable=()):
    return lambda *args: authorize(*args, attachable=attachable)


def confine(con):
    """Confine a connection inside the app's process: no ATTACH at all, so all its data stays under the page cap."""
    _cap_heap(_SHARED_HEAP_BYTES)
    _limit_connection(con, 1024 * 1024)
    if hasattr(con, "setlimit"):
        con.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 1)  # VACUUM needs one
    con.execute("PRAGMA temp_store=2")  # nothing of the learner's goes to temporary files on disk
    con.execute("PRAGMA max_page_count=%d" % _MAX_PLAYGROUND_PAGES)
    con.execute("PRAGMA temp.max_page_count=%d" % _MAX_PLAYGROUND_PAGES)
    con.set_authorizer(_playground_authorizer())
    return con


def vacuum(cursor, statement):
    """Run a bare VACUUM on a confined connection. It attaches a throwaway database itself, which is allowed only here."""
    con = cursor.connection
    con.set_authorizer(_playground_authorizer(attachable=("",)))
    try:
        cursor.execute(statement)
    finally:
        con.set_authorizer(_playground_authorizer())


@contextlib.contextmanager
def time_limit(con, seconds):
    """Interrupt whatever ``con`` is running once ``seconds`` have passed (raises sqlite3.OperationalError)."""
    end = time.monotonic() + seconds
    con.set_progress_handler(lambda: time.monotonic() > end, 100)
    try:
        yield
    finally:
        con.set_progress_handler(None, 0)
