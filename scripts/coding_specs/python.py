"""Python academy coding labs: one distinct task per lab (see scripts/build_coding_labs.py)."""

LABS: list[dict] = []


def _lab(num, topic, title, fn, task, starter, ref, cases):
    n = int(num)
    idx = (n % 10 == 0 and n // 10) or n // 10 + 1
    LABS.append({"slug": f"academy-python-{num}-{topic}-{idx}", "title": title, "fn": fn, "task": task.strip(),
                 "starter": starter.lstrip("\n"), "ref": ref.lstrip("\n"), "cases": [list(c) for c in cases]})


def _raises(exc, call):
    """Expression that is None only when `call` (function, arguments) raises `exc`."""
    return f"__import__('unittest').TestCase().assertRaises({exc}, {call})"


def _ns(source, expr):
    """Expression that runs helper `source` in a namespace `n` next to the learner's code, then evaluates `expr`."""
    return f"(lambda n: (exec({source!r}, n), eval({expr!r}, n))[1])(dict(globals()))"


# --- Data processing ---------------------------------------------------------
T = "integration-data-processing"

_lab("020", T, "Events: split a click stream into sessions", "sessionize", """
Implement sessionize(events, gap) that splits each user's events into sessions.
events is a list of (user, timestamp) tuples in any order; gap is a number of seconds.
Two consecutive events of one user (in time order) belong to the same session when the time between them is <= gap.
Return a dict {user: [[start, end, count], ...]} with sessions in time order. An empty list returns {}.
Do not modify the input.
""", """
def sessionize(events, gap):
    pass
""", """
def sessionize(events, gap):
    out = {}
    for user, ts in sorted(events):
        sessions = out.setdefault(user, [])
        if sessions and ts - sessions[-1][1] <= gap:
            sessions[-1][1] = ts
            sessions[-1][2] += 1
        else:
            sessions.append([ts, ts, 1])
    return out
""", [
    ("sessionize([('a', 0), ('a', 10), ('a', 100)], 30)", "{'a': [[0, 10, 2], [100, 100, 1]]}"),
    ("sessionize([], 30)", "{}"),
    ("sessionize([('a', 50), ('b', 1), ('a', 20)], 30)", "{'a': [[20, 50, 2]], 'b': [[1, 1, 1]]}"),
    ("sessionize([('a', 0), ('a', 31)], 30)", "{'a': [[0, 0, 1], [31, 31, 1]]}"),
    ("sessionize([('a', 0), ('a', 25), ('a', 50), ('a', 75)], 30)", "{'a': [[0, 75, 4]]}"),
])

_lab("030", T, "Records: left join with column collisions", "left_join", """
Implement left_join(left, right, key) that joins two lists of dicts on the column key.
Every left row appears in left order. If several right rows share its key, emit one output row per match, in right order.
Right columns other than key are added to the row; when a name already exists in the left row, store the right value
under name + '_right'. A left row with no match is kept, and every non-key column seen anywhere in right is added with
None (using the same '_right' rule). A key value of None never matches. Do not modify the inputs.
""", """
def left_join(left, right, key):
    pass
""", """
def left_join(left, right, key):
    index, columns = {}, []
    for r in right:
        index.setdefault(r[key], []).append(r)
        columns += [c for c in r if c != key and c not in columns]
    out = []
    for row in left:
        matches = index.get(row[key]) if row[key] is not None else None
        for m in matches or [dict.fromkeys(columns)]:
            joined = dict(row)
            for c, v in m.items():
                if c != key:
                    joined[c + '_right' if c in row else c] = v
            out.append(joined)
    return out
""", [
    ("left_join([{'id': 1, 'name': 'a'}], [{'id': 1, 'team': 'ops'}], 'id')", "[{'id': 1, 'name': 'a', 'team': 'ops'}]"),
    ("left_join([{'id': 2}], [{'id': 1, 'team': 'ops'}], 'id')", "[{'id': 2, 'team': None}]"),
    ("left_join([{'id': 1, 'name': 'a'}], [{'id': 1, 'name': 'x'}, {'id': 1, 'name': 'y'}], 'id')",
     "[{'id': 1, 'name': 'a', 'name_right': 'x'}, {'id': 1, 'name': 'a', 'name_right': 'y'}]"),
    ("left_join([{'id': None}], [{'id': None, 'v': 1}], 'id')", "[{'id': None, 'v': None}]"),
    ("left_join([], [{'id': 1}], 'id')", "[]"),
    ("(lambda l: (left_join(l, [{'k': 1, 'v': 2}], 'k'), l)[1])([{'k': 1}])", "[{'k': 1}]"),
])

_lab("040", T, "Metrics: tumbling-window totals with empty windows", "window_totals", """
Implement window_totals(samples, width) that sums samples into fixed time windows.
samples is a list of (timestamp, value) with non-negative integer timestamps in any order; width is a positive integer.
The window of a sample starts at timestamp // width * width. Return a list of (window_start, total) from the earliest
window to the latest one, including windows with no samples (total 0). No samples returns [].
A width below 1 raises ValueError.
""", """
def window_totals(samples, width):
    pass
""", """
def window_totals(samples, width):
    if width < 1:
        raise ValueError('width must be positive')
    totals = {}
    for ts, value in samples:
        start = ts // width * width
        totals[start] = totals.get(start, 0) + value
    if not totals:
        return []
    return [(s, totals.get(s, 0)) for s in range(min(totals), max(totals) + 1, width)]
""", [
    ("window_totals([(1, 5), (8, 2), (31, 1)], 10)", "[(0, 7), (10, 0), (20, 0), (30, 1)]"),
    ("window_totals([], 10)", "[]"),
    ("window_totals([(25, 1), (12, 2), (19, 3)], 10)", "[(10, 5), (20, 1)]"),
    ("window_totals([(10, 4), (9, 1)], 10)", "[(0, 1), (10, 4)]"),
    (_raises("ValueError", "window_totals, [(1, 1)], 0"), "None"),
])

_lab("050", T, "Pipelines: order steps by their dependencies", "run_order", """
Implement run_order(deps) that returns the order in which pipeline steps can run.
deps maps a step name to the list of steps it depends on. A step that only appears inside a list has no dependencies.
Whenever several steps are ready, take the alphabetically smallest one first. Return the list of all step names.
If the dependencies contain a cycle, raise ValueError. An empty dict returns [].
""", """
def run_order(deps):
    pass
""", """
def run_order(deps):
    pending = {k: set(v) for k, v in deps.items()}
    for values in deps.values():
        for v in values:
            pending.setdefault(v, set())
    order = []
    while pending:
        ready = [k for k, v in pending.items() if not v]
        if not ready:
            raise ValueError('cycle')
        step = min(ready)
        del pending[step]
        for v in pending.values():
            v.discard(step)
        order.append(step)
    return order
""", [
    ("run_order({'load': ['clean'], 'clean': ['fetch'], 'fetch': []})", "['fetch', 'clean', 'load']"),
    ("run_order({})", "[]"),
    ("run_order({'report': ['b', 'a']})", "['a', 'b', 'report']"),
    ("run_order({'z': [], 'a': ['z'], 'm': []})", "['m', 'z', 'a']"),
    (_raises("ValueError", "run_order, {'a': ['b'], 'b': ['a']}"), "None"),
    (_raises("ValueError", "run_order, {'a': ['a']}"), "None"),
])

_lab("060", T, "CSV import: separate good rows from rejects", "load_orders", """
Implement load_orders(text) that parses CSV text of orders and separates bad lines.
The first line is the header and contains the columns id, qty and price, in any order (other columns are ignored).
Fields may be quoted and may contain commas. A row is valid when id is not blank, qty is an integer > 0 and price is a
number >= 0. Surrounding spaces in id are removed. Return (rows, rejects): rows is a list of
{'id': str, 'qty': int, 'price': float} and rejects is the list of 1-based data-row numbers (header not counted) of the
invalid rows, including rows that miss a field. Blank lines are not rows. Empty text returns ([], []).
""", """
def load_orders(text):
    pass
""", """
import csv
import io


def load_orders(text):
    rows, rejects = [], []
    for number, rec in enumerate(csv.DictReader(io.StringIO(text)), 1):
        try:
            ident = rec['id'].strip()
            qty = int(rec['qty'])
            price = float(rec['price'])
            if not ident or qty <= 0 or not 0 <= price < float('inf'):
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            rejects.append(number)
            continue
        rows.append({'id': ident, 'qty': qty, 'price': price})
    return rows, rejects
""", [
    ("load_orders('id,qty,price\\nA1,2,9.5\\nA2,x,1\\n')", "([{'id': 'A1', 'qty': 2, 'price': 9.5}], [2])"),
    ("load_orders('')", "([], [])"),
    ("load_orders('price,note,id,qty\\n3,\"a,b\",\"K,9\",1\\n')", "([{'id': 'K,9', 'qty': 1, 'price': 3.0}], [])"),
    ("load_orders('id,qty,price\\n ,1,1\\nB,0,1\\nC,1,-1\\nD,1\\n')", "([], [1, 2, 3, 4])"),
    ("load_orders('id,qty,price\\n\\n E ,3,0\\n')", "([{'id': 'E', 'qty': 3, 'price': 0.0}], [])"),
])

_lab("070", T, "Reporting: pivot long rows into a wide table", "pivot_wide", """
Implement pivot_wide(rows) that turns (entity, metric, value) triples into one dict per entity.
Return a list of dicts in order of each entity's first appearance. Each dict is {'entity': name, <metric>: value, ...}
and has a key for every metric found anywhere in rows, in alphabetical order after 'entity'. A missing combination
is None. When the same (entity, metric) appears more than once, add the values. No rows returns [].
""", """
def pivot_wide(rows):
    pass
""", """
def pivot_wide(rows):
    metrics = sorted({m for _, m, _ in rows})
    table = {}
    for entity, metric, value in rows:
        rec = table.setdefault(entity, {'entity': entity, **dict.fromkeys(metrics)})
        rec[metric] = value if rec[metric] is None else rec[metric] + value
    return list(table.values())
""", [
    ("pivot_wide([('web', 'cpu', 5), ('db', 'mem', 7)])",
     "[{'entity': 'web', 'cpu': 5, 'mem': None}, {'entity': 'db', 'cpu': None, 'mem': 7}]"),
    ("pivot_wide([])", "[]"),
    ("pivot_wide([('a', 'x', 1), ('a', 'x', 2)])", "[{'entity': 'a', 'x': 3}]"),
    ("list(pivot_wide([('a', 'z', 1), ('a', 'b', 2)])[0])", "['entity', 'b', 'z']"),
    ("pivot_wide([('a', 'x', 0), ('b', 'y', 1), ('a', 'y', 2)])",
     "[{'entity': 'a', 'x': 0, 'y': 2}, {'entity': 'b', 'x': None, 'y': 1}]"),
])

_lab("080", T, "Feeds: merge sorted sources and drop replays", "merge_feeds", """
Implement merge_feeds(*feeds) as a generator that merges several already sorted event feeds.
Each feed is an iterable of (timestamp, event_id, payload) sorted by (timestamp, event_id). Yield all events in
(timestamp, event_id) order. When the same (timestamp, event_id) appears again, in the same or another feed, yield only
the first one in argument order. Feeds may be endless, so consume them lazily. With no feeds, yield nothing.
""", """
def merge_feeds(*feeds):
    pass
""", """
import heapq


def merge_feeds(*feeds):
    last = None
    for event in heapq.merge(*feeds, key=lambda e: (e[0], e[1])):
        if (event[0], event[1]) != last:
            last = (event[0], event[1])
            yield event
""", [
    ("list(merge_feeds([(1, 'a', 'x'), (3, 'c', 'z')], [(2, 'b', 'y')]))", "[(1, 'a', 'x'), (2, 'b', 'y'), (3, 'c', 'z')]"),
    ("list(merge_feeds())", "[]"),
    ("list(merge_feeds([(1, 'a', 'first')], [(1, 'a', 'second')]))", "[(1, 'a', 'first')]"),
    ("list(merge_feeds([(1, 'a', 0), (1, 'a', 1), (1, 'b', 2)], []))", "[(1, 'a', 0), (1, 'b', 2)]"),
    ("list(__import__('itertools').islice(merge_feeds((i, 'e', i) for i in __import__('itertools').count()), 3))",
     "[(0, 'e', 0), (1, 'e', 1), (2, 'e', 2)]"),
])

# --- Exceptions and hardening ------------------------------------------------
T = "security-exceptions"

_lab("016", T, "Resilience: retry only the errors you expect", "retry_call", """
Implement retry_call(func, attempts, retry_on) that calls func() again after expected failures.
retry_on is an exception class or a tuple of classes. Call func up to attempts times in total and return its result.
When it raises one of retry_on, try again; after the last attempt, let that last exception propagate. Any other
exception propagates immediately without another call. attempts below 1 raises ValueError and never calls func.
""", """
def retry_call(func, attempts, retry_on):
    pass
""", """
def retry_call(func, attempts, retry_on):
    if attempts < 1:
        raise ValueError('attempts must be at least 1')
    for attempt in range(1, attempts + 1):
        try:
            return func()
        except retry_on:
            if attempt == attempts:
                raise
""", [
    ("retry_call(iter([7]).__next__, 3, ValueError)", "7"),
    ("(lambda it: retry_call(lambda: int(next(it)), 3, ValueError))(iter(['x', 'y', '5']))", "5"),
    (_ns("calls = []\ndef f():\n    calls.append(1)\n    raise KeyError('k')",
         "(__import__('unittest').TestCase().assertRaises(KeyError, retry_call, f, 3, ValueError), len(calls))[1]"), "1"),
    (_ns("calls = []\ndef f():\n    calls.append(1)\n    raise OSError(len(calls))",
         "(__import__('unittest').TestCase().assertRaises(OSError, retry_call, f, 3, (OSError,)), len(calls))[1]"), "3"),
    (_raises("ValueError", "retry_call, lambda: 1, 0, KeyError"), "None"),
])

_lab("026", T, "Uploads: block path traversal", "safe_join", """
Implement safe_join(root, user_path) that returns a path guaranteed to stay inside root.
root is an absolute POSIX path. Join user_path to it, resolve '.', '..' and repeated slashes, and return the result.
Raise ValueError when user_path is empty, is absolute, contains a NUL character, or resolves to anything that is not
strictly inside root (root itself is rejected, and so is a sibling such as /srv/data-old for root /srv/data).
Do not touch the file system.
""", """
def safe_join(root, user_path):
    pass
""", """
import posixpath


def safe_join(root, user_path):
    if not user_path or user_path.startswith('/') or '\\x00' in user_path:
        raise ValueError('bad path')
    base = posixpath.normpath(root)
    full = posixpath.normpath(posixpath.join(base, user_path))
    if full == base or not full.startswith(base.rstrip('/') + '/'):
        raise ValueError('outside root')
    return full
""", [
    ("safe_join('/srv/data', 'a/b.txt')", "'/srv/data/a/b.txt'"),
    ("safe_join('/srv/data/', './x//y/../z')", "'/srv/data/x/z'"),
    (_raises("ValueError", "safe_join, '/srv/data', '../data-old/secret'"), "None"),
    (_raises("ValueError", "safe_join, '/srv/data', '/etc/passwd'"), "None"),
    (_raises("ValueError", "safe_join, '/srv/data', 'a/..'"), "None"),
    (_raises("ValueError", "safe_join, '/srv/data', ''"), "None"),
    (_raises("ValueError", "safe_join, '/srv/data', 'a\\x00b'"), "None"),
    ("safe_join('/', 'etc')", "'/etc'"),
])

_lab("036", T, "Incidents: summarise an exception chain", "error_chain", """
Implement error_chain(exc) that returns the chain of errors behind an exception.
Return a list of 'TypeName: message' strings, starting with exc and ending with the root cause. Follow __cause__ when it
is set; otherwise follow __context__ unless __suppress_context__ is true. An exception with an empty message is written
as just 'TypeName'. Stop if an exception would appear a second time (the chain may contain a loop).
""", """
def error_chain(exc):
    pass
""", """
def error_chain(exc):
    seen, out = set(), []
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        text = str(exc)
        out.append(f'{type(exc).__name__}: {text}' if text else type(exc).__name__)
        if exc.__cause__ is not None:
            exc = exc.__cause__
        elif not exc.__suppress_context__:
            exc = exc.__context__
        else:
            exc = None
    return out
""", [
    ("error_chain(ValueError('bad input'))", "['ValueError: bad input']"),
    (_ns("try:\n    try:\n        {}['k']\n    except KeyError as e:\n        raise RuntimeError('load failed') from e\nexcept RuntimeError as e:\n    err = e",
         "error_chain(err)"), "['RuntimeError: load failed', \"KeyError: 'k'\"]"),
    (_ns("try:\n    try:\n        raise OSError('disk')\n    except OSError:\n        raise ValueError()\nexcept ValueError as e:\n    err = e",
         "error_chain(err)"), "['ValueError', 'OSError: disk']"),
    (_ns("try:\n    try:\n        raise OSError('disk')\n    except OSError:\n        raise ValueError('clean') from None\nexcept ValueError as e:\n    err = e",
         "error_chain(err)"), "['ValueError: clean']"),
    (_ns("a = ValueError('a')\nb = TypeError('b')\na.__cause__ = b\nb.__cause__ = a", "error_chain(a)"),
     "['ValueError: a', 'TypeError: b']"),
])

_lab("046", T, "API errors: answer without leaking internals", "error_response", """
Implement error_response(exc, request_id) that turns an exception into a safe API error.
Return (status, body) where body is {'error': text, 'request_id': request_id}.
ValueError -> 400 with str(exc) as text. PermissionError -> 403 'forbidden'. KeyError or FileNotFoundError -> 404
'not found'. TimeoutError -> 504 'upstream timeout'. Every other exception -> 500 'internal error'.
Subclasses count as their parent class. Only the 400 case may show the exception message, and UnicodeError (a subclass
of ValueError) is treated as an ordinary internal error.
""", """
def error_response(exc, request_id):
    pass
""", """
def error_response(exc, request_id):
    if isinstance(exc, UnicodeError):
        status, text = 500, 'internal error'
    elif isinstance(exc, ValueError):
        status, text = 400, str(exc)
    elif isinstance(exc, PermissionError):
        status, text = 403, 'forbidden'
    elif isinstance(exc, (KeyError, FileNotFoundError)):
        status, text = 404, 'not found'
    elif isinstance(exc, TimeoutError):
        status, text = 504, 'upstream timeout'
    else:
        status, text = 500, 'internal error'
    return status, {'error': text, 'request_id': request_id}
""", [
    ("error_response(ValueError('qty must be positive'), 'r1')", "(400, {'error': 'qty must be positive', 'request_id': 'r1'})"),
    ("error_response(PermissionError('/etc/shadow'), 'r2')", "(403, {'error': 'forbidden', 'request_id': 'r2'})"),
    ("error_response(FileNotFoundError('/var/db'), 'r3')", "(404, {'error': 'not found', 'request_id': 'r3'})"),
    ("error_response(TimeoutError('db01:5432'), 'r4')", "(504, {'error': 'upstream timeout', 'request_id': 'r4'})"),
    ("error_response(RuntimeError('password=abc'), 'r5')", "(500, {'error': 'internal error', 'request_id': 'r5'})"),
    ("error_response(UnicodeDecodeError('utf-8', b'\\xff', 0, 1, 'x'), 'r6')[0]", "500"),
    ("error_response(__import__('json').JSONDecodeError('bad', 'x', 0), 'r7')[0]", "400"),
])

_lab("056", T, "Config: report every invalid setting at once", "check_settings", """
Implement check_settings(cfg) that validates service settings and reports all problems together.
Rules: 'host' is a non-blank string; 'port' is an int from 1 to 65535 (True and False are not ints here);
'tls' is a bool and may be omitted (default False); any other key is unknown.
When everything is valid, return a new dict {'host', 'port', 'tls'}. Otherwise raise ValueError whose args[0] is a list
of the names of the offending keys, sorted alphabetically (a missing host or port counts). Do not modify cfg.
""", """
def check_settings(cfg):
    pass
""", """
def check_settings(cfg):
    bad = [k for k in cfg if k not in ('host', 'port', 'tls')]
    host, port, tls = cfg.get('host'), cfg.get('port'), cfg.get('tls', False)
    if not isinstance(host, str) or not host.strip():
        bad.append('host')
    if type(port) is not int or not 1 <= port <= 65535:
        bad.append('port')
    if not isinstance(tls, bool):
        bad.append('tls')
    if bad:
        raise ValueError(sorted(bad))
    return {'host': host, 'port': port, 'tls': tls}
""", [
    ("check_settings({'host': 'db', 'port': 5432})", "{'host': 'db', 'port': 5432, 'tls': False}"),
    ("check_settings({'host': 'a', 'port': 65535, 'tls': True})", "{'host': 'a', 'port': 65535, 'tls': True}"),
    (_ns("try:\n    check_settings({'port': 0, 'tls': 'yes', 'debug': 1})\n    got = None\nexcept ValueError as e:\n    got = e.args[0]", "got"),
     "['debug', 'host', 'port', 'tls']"),
    (_raises("ValueError", "check_settings, {'host': '  ', 'port': 80}"), "None"),
    (_raises("ValueError", "check_settings, {'host': 'a', 'port': True}"), "None"),
    (_raises("ValueError", "check_settings, {'host': 'a', 'port': '80'}"), "None"),
])

_BREAKER = """
t = [0]
b = CircuitBreaker(2, 10, lambda: t[0])
def ok():
    return 'ok'
def bad():
    raise OSError('down')
def step(f):
    try:
        return b.call(f)
    except OSError:
        return 'err'
    except RuntimeError:
        return 'open'
"""

_lab("066", T, "Resilience: circuit breaker with recovery", "CircuitBreaker", """
Implement CircuitBreaker(threshold, reset_after, clock) with a method call(func) that stops calling a failing service.
clock() returns the current time in seconds. call(func) runs func() and returns its result; exceptions from func
propagate unchanged. After threshold failures in a row the breaker opens: while less than reset_after seconds have
passed since it opened, call raises RuntimeError without calling func. After that, one trial call is allowed: success
closes the breaker and clears the failure count; failure opens it again for another reset_after seconds.
Any success resets the count of consecutive failures.
""", """
class CircuitBreaker:
    def __init__(self, threshold, reset_after, clock):
        pass

    def call(self, func):
        pass
""", """
class CircuitBreaker:
    def __init__(self, threshold, reset_after, clock):
        self.threshold, self.reset_after, self.clock = threshold, reset_after, clock
        self.failures = 0
        self.opened_at = None

    def call(self, func):
        if self.opened_at is not None and self.clock() - self.opened_at < self.reset_after:
            raise RuntimeError('circuit open')
        try:
            result = func()
        except Exception:
            self.failures += 1
            if self.opened_at is not None or self.failures >= self.threshold:
                self.opened_at = self.clock()
            raise
        self.failures, self.opened_at = 0, None
        return result
""", [
    (_ns(_BREAKER, "[step(bad), step(bad), step(ok)]"), "['err', 'err', 'open']"),
    (_ns(_BREAKER, "[step(bad), step(ok), step(bad), step(ok)]"), "['err', 'ok', 'err', 'ok']"),
    (_ns(_BREAKER, "[step(bad), step(bad), t.__setitem__(0, 9), step(ok), t.__setitem__(0, 10), step(ok), step(bad), step(ok)]"),
     "['err', 'err', None, 'open', None, 'ok', 'err', 'ok']"),
    (_ns(_BREAKER, "[step(bad), step(bad), t.__setitem__(0, 10), step(bad), step(ok), t.__setitem__(0, 19), step(ok), t.__setitem__(0, 20), step(ok)]"),
     "['err', 'err', None, 'err', 'open', None, 'open', None, 'ok']"),
    (_ns(_BREAKER + "calls = []\ndef spy():\n    calls.append(1)\n    raise OSError\n",
         "([step(spy) for _ in range(5)], len(calls))[1]"), "2"),
])

_lab("076", T, "State changes: apply all updates or none", "apply_updates", """
Implement apply_updates(state, updates) so a batch of changes to a dict is all-or-nothing.
updates is a list of (key, func) pairs. In order, set state[key] = func(state[key]) if the key exists, or func(None)
if it does not. If any func raises, restore state exactly as it was (same dict object, changed values restored, added
keys removed) and let the exception propagate. On success return the number of updates applied.
""", """
def apply_updates(state, updates):
    pass
""", """
def apply_updates(state, updates):
    before = dict(state)
    try:
        for key, func in updates:
            state[key] = func(state.get(key))
    except BaseException:
        state.clear()
        state.update(before)
        raise
    return len(updates)
""", [
    ("(lambda s: (apply_updates(s, [('a', lambda v: v + 1)]), s))({'a': 1})", "(1, {'a': 2})"),
    ("(lambda s: (apply_updates(s, [('b', lambda v: v is None)]), s))({})", "(1, {'b': True})"),
    (_ns("s = {'a': 1}\ntry:\n    apply_updates(s, [('a', lambda v: 100), ('new', lambda v: 2), ('a', lambda v: 1 / 0)])\nexcept ZeroDivisionError:\n    pass", "s"),
     "{'a': 1}"),
    (_raises("ZeroDivisionError", "apply_updates, {}, [('x', lambda v: 1 / 0)]"), "None"),
    ("apply_updates({'a': 1}, [])", "0"),
    ("(lambda s: (apply_updates(s, [('n', lambda v: 1), ('n', lambda v: v * 5)]), s['n']))({})", "(2, 5)"),
])

# --- Command-line interfaces -------------------------------------------------
T = "automation-cli"

_lab("017", T, "CLI: read long options and positionals", "split_args", """
Implement split_args(argv) that separates long options from positional arguments.
Return (options, positionals). '--name=value' sets options['name'] = 'value' (split at the first '=').
'--name' followed by a token that does not start with '-' takes that token as its value. Otherwise '--name' is True.
A bare '--' ends option parsing: every later token is positional and '--' itself is dropped.
A repeated option keeps the last value. Values are strings (or True).
""", """
def split_args(argv):
    pass
""", """
def split_args(argv):
    options, positionals = {}, []
    i = 0
    while i < len(argv):
        token = argv[i]
        if token == '--':
            positionals += argv[i + 1:]
            break
        if token.startswith('--'):
            name, eq, value = token[2:].partition('=')
            if eq:
                options[name] = value
            elif i + 1 < len(argv) and not argv[i + 1].startswith('-'):
                options[name] = argv[i + 1]
                i += 1
            else:
                options[name] = True
        else:
            positionals.append(token)
        i += 1
    return options, positionals
""", [
    ("split_args(['deploy', '--env', 'prod', '--force'])", "({'env': 'prod', 'force': True}, ['deploy'])"),
    ("split_args([])", "({}, [])"),
    ("split_args(['--filter=a=b', '--n='])", "({'filter': 'a=b', 'n': ''}, [])"),
    ("split_args(['--dry-run', '--tag', 'v1', '--tag', 'v2'])", "({'dry-run': True, 'tag': 'v2'}, [])"),
    ("split_args(['--v', '--', '--not', 'x'])", "({'v': True}, ['--not', 'x'])"),
])

_lab("027", T, "CLI: expand bundled short flags", "expand_short_flags", """
Implement expand_short_flags(argv, takes_value) that expands bundled short options such as -xvf.
takes_value is a set of option letters that need a value. '-abc' becomes '-a', '-b', '-c'. When a letter that takes a
value is reached, the rest of the token is its value ('-n5' -> '-n', '5'); if nothing is left, the next token is its
value and is copied unchanged, even if it starts with '-'. Raise ValueError when that value is missing.
Tokens that are '-', do not start with '-', or start with '--' are copied unchanged. After '--' everything is unchanged.
""", """
def expand_short_flags(argv, takes_value):
    pass
""", """
def expand_short_flags(argv, takes_value):
    out = []
    tokens = iter(argv)
    for token in tokens:
        if token == '--':
            out.append(token)
            out.extend(tokens)
            break
        if len(token) < 2 or token[0] != '-' or token[1] == '-':
            out.append(token)
            continue
        for i in range(1, len(token)):
            letter = token[i]
            out.append('-' + letter)
            if letter in takes_value:
                value = token[i + 1:]
                if not value:
                    value = next(tokens, None)
                    if value is None:
                        raise ValueError('missing value for -' + letter)
                out.append(value)
                break
    return out
""", [
    ("expand_short_flags(['-xvf', 'a.tar'], {'f'})", "['-x', '-v', '-f', 'a.tar']"),
    ("expand_short_flags(['-n5', '-qn', '-1'], {'n'})", "['-n', '5', '-q', '-n', '-1']"),
    ("expand_short_flags(['-', '--all', 'file'], set())", "['-', '--all', 'file']"),
    ("expand_short_flags(['-ab', '--', '-cd'], set())", "['-a', '-b', '--', '-cd']"),
    (_raises("ValueError", "expand_short_flags, ['-vn'], {'n'}"), "None"),
])

_lab("037", T, "CLI: argparse with subcommands", "build_parser", """
Implement build_parser() that returns an argparse.ArgumentParser for a backup tool.
A global flag -v/--verbose can be repeated and counts (default 0), giving args.verbose. A subcommand is required and is
stored in args.command. 'create SOURCE [SOURCE ...]' gives args.sources (list) and has --level, an int limited to 1-9
(default 6). 'restore ARCHIVE' gives args.archive and has --dest (default '.'). Invalid input must make parse_args
exit with SystemExit, as argparse does by default.
""", """
import argparse


def build_parser():
    pass
""", """
import argparse


def build_parser():
    parser = argparse.ArgumentParser(prog='backup')
    parser.add_argument('-v', '--verbose', action='count', default=0)
    sub = parser.add_subparsers(dest='command', required=True)
    create = sub.add_parser('create')
    create.add_argument('sources', nargs='+')
    create.add_argument('--level', type=int, choices=range(1, 10), default=6)
    restore = sub.add_parser('restore')
    restore.add_argument('archive')
    restore.add_argument('--dest', default='.')
    return parser
""", [
    ("vars(build_parser().parse_args(['create', '/etc']))", "{'verbose': 0, 'command': 'create', 'sources': ['/etc'], 'level': 6}"),
    ("vars(build_parser().parse_args(['-vv', 'restore', 'a.tgz']))", "{'verbose': 2, 'command': 'restore', 'archive': 'a.tgz', 'dest': '.'}"),
    ("vars(build_parser().parse_args(['create', 'a', 'b', '--level', '9']))['level']", "9"),
    (_raises("SystemExit", "build_parser().parse_args, []"), "None"),
    (_raises("SystemExit", "build_parser().parse_args, ['create', 'a', '--level', '10']"), "None"),
    (_raises("SystemExit", "build_parser().parse_args, ['create']"), "None"),
])

_lab("047", T, "CLI: print an aligned text table", "render_table", """
Implement render_table(headers, rows) that formats rows as an aligned plain-text table.
Each column is as wide as its longest cell (header included). Cells are separated by two spaces. A column whose data
cells are all int or float (and there is at least one data row) is right-aligned, its header too; other columns are
left-aligned. None is shown as '-' and does not stop a column being numeric. Put a line of dashes, one group per column,
under the header. Strip trailing spaces from every line and join lines with '\\n' (no final newline).
""", """
def render_table(headers, rows):
    pass
""", """
def render_table(headers, rows):
    numeric = [bool(rows) and all(r[i] is None or isinstance(r[i], (int, float)) for r in rows)
               for i in range(len(headers))]
    text = [[str(h) for h in headers]] + [['-' if c is None else str(c) for c in r] for r in rows]
    widths = [max(len(r[i]) for r in text) for i in range(len(headers))]
    text.insert(1, ['-' * w for w in widths])
    return '\\n'.join('  '.join(c.rjust(w) if n else c.ljust(w) for c, w, n in zip(r, widths, numeric)).rstrip()
                     for r in text)
""", [
    ("render_table(['name', 'cpu'], [['web', 5], ['database', 40]])", "'name      cpu\\n--------  ---\\nweb         5\\ndatabase   40'"),
    ("render_table(['id'], [])", "'id\\n--'"),
    ("render_table(['n', 'host'], [[1, 'a'], [None, 'bb']])", "'n  host\\n-  ----\\n1  a\\n-  bb'"),
    ("render_table(['mixed', 'x'], [[1, 'y'], ['abcdefg', None]])", "'mixed    x\\n-------  -\\n1        y\\nabcdefg  -'"),
    ("render_table(['load'], [[0.5], [12.25]])", "' load\\n-----\\n  0.5\\n12.25'"),
])

_lab("057", T, "CLI: choose a monitoring exit code", "exit_status", """
Implement exit_status(checks, warn_only=()) that turns health-check results into a process exit code and summary.
checks is a list of (name, state) where state is 'ok', 'warn', 'fail' or 'unknown'. A 'fail' of a name listed in
warn_only counts as 'warn'. Return (code, line). code is 2 if any check fails, else 3 if any is unknown, else 1 if any
warns, else 0. line is 'OK: N checks' when code is 0; otherwise '<CRITICAL|UNKNOWN|WARNING>: ' plus the comma-and-space
separated names of the checks in that worst state, in input order. No checks at all is (3, 'UNKNOWN: no checks').
""", """
def exit_status(checks, warn_only=()):
    pass
""", """
def exit_status(checks, warn_only=()):
    if not checks:
        return 3, 'UNKNOWN: no checks'
    states = [(n, 'warn' if s == 'fail' and n in warn_only else s) for n, s in checks]
    for state, code, label in (('fail', 2, 'CRITICAL'), ('unknown', 3, 'UNKNOWN'), ('warn', 1, 'WARNING')):
        names = [n for n, s in states if s == state]
        if names:
            return code, f'{label}: ' + ', '.join(names)
    return 0, f'OK: {len(checks)} checks'
""", [
    ("exit_status([('disk', 'ok'), ('cpu', 'warn')])", "(1, 'WARNING: cpu')"),
    ("exit_status([('a', 'ok'), ('b', 'ok')])", "(0, 'OK: 2 checks')"),
    ("exit_status([('a', 'unknown'), ('b', 'fail'), ('c', 'warn'), ('d', 'fail')])", "(2, 'CRITICAL: b, d')"),
    ("exit_status([('a', 'warn'), ('b', 'unknown')])", "(3, 'UNKNOWN: b')"),
    ("exit_status([('cert', 'fail'), ('ntp', 'warn')], warn_only=['cert'])", "(1, 'WARNING: cert, ntp')"),
    ("exit_status([])", "(3, 'UNKNOWN: no checks')"),
])

_lab("067", T, "CLI: suggest the intended command", "suggest_command", """
Implement suggest_command(typed, commands) that answers 'did you mean?' for a mistyped command.
Use the edit distance where inserting, deleting or replacing one character costs 1 and swapping two neighbouring
characters also costs 1. Compare case-insensitively. Return the list of commands with the smallest distance, sorted
alphabetically, but only if that distance is at most 2 and smaller than the length of typed; otherwise return [].
""", """
def suggest_command(typed, commands):
    pass
""", """
def suggest_command(typed, commands):
    def distance(a, b):
        d = [[i + j if i * j == 0 else 0 for j in range(len(b) + 1)] for i in range(len(a) + 1)]
        for i in range(1, len(a) + 1):
            for j in range(1, len(b) + 1):
                d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
                if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                    d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
        return d[-1][-1]

    scores = {c: distance(typed.lower(), c.lower()) for c in commands}
    best = min(scores.values(), default=3)
    if best > 2 or best >= len(typed):
        return []
    return sorted(c for c, s in scores.items() if s == best)
""", [
    ("suggest_command('stauts', ['status', 'start', 'stop'])", "['status']"),
    ("suggest_command('lgo', ['log', 'lso', 'deploy'])", "['log', 'lso']"),
    ("suggest_command('Deply', ['deploy'])", "['deploy']"),
    ("suggest_command('xyzzy', ['status', 'stop'])", "[]"),
    ("suggest_command('q', ['ps', 'rm'])", "[]"),
    ("suggest_command('x', [])", "[]"),
])

_lab("077", T, "CLI: layer defaults, environment and flags", "resolve_config", """
Implement resolve_config(defaults, env, flags, prefix) that merges a tool's settings from three layers.
Only keys of defaults are settings. env maps variable names to strings; the variable for key 'max_jobs' and prefix
'APP' is 'APP_MAX_JOBS'. flags maps keys to values already typed, with None meaning not given. A flag beats the
environment, which beats the default. Convert environment strings to the type of the default: bool accepts
1/true/yes and 0/false/no in any case, int and float are parsed, str is kept. A bad value raises ValueError.
An empty environment string counts as unset. Return a new dict.
""", """
def resolve_config(defaults, env, flags, prefix):
    pass
""", """
def resolve_config(defaults, env, flags, prefix):
    out = {}
    for key, default in defaults.items():
        value = default
        raw = env.get(f'{prefix}_{key.upper()}', '')
        if flags.get(key) is not None:
            value = flags[key]
        elif raw:
            if isinstance(default, bool):
                low = raw.lower()
                if low not in ('1', 'true', 'yes', '0', 'false', 'no'):
                    raise ValueError(f'bad boolean for {key}: {raw}')
                value = low in ('1', 'true', 'yes')
            else:
                value = type(default)(raw)
        out[key] = value
    return out
""", [
    ("resolve_config({'jobs': 2, 'name': 'x'}, {'APP_JOBS': '8'}, {'name': 'y'}, 'APP')", "{'jobs': 8, 'name': 'y'}"),
    ("resolve_config({'jobs': 2}, {'APP_JOBS': '8'}, {'jobs': 0}, 'APP')", "{'jobs': 0}"),
    ("resolve_config({'dry': True}, {'T_DRY': 'No'}, {'dry': None}, 'T')", "{'dry': False}"),
    ("resolve_config({'rate': 1.5, 'jobs': 3}, {'T_RATE': '2', 'T_JOBS': '', 'T_OTHER': '1'}, {'zzz': 1}, 'T')",
     "{'rate': 2.0, 'jobs': 3}"),
    (_raises("ValueError", "resolve_config, {'dry': False}, {'T_DRY': 'maybe'}, {}, 'T'"), "None"),
    (_raises("ValueError", "resolve_config, {'jobs': 1}, {'T_JOBS': 'many'}, {}, 'T'"), "None"),
])

# --- Logging -----------------------------------------------------------------
T = "production-logging"

_RING = """
import logging
out = []
class Sink(logging.Handler):
    def emit(self, record):
        out.append(record.getMessage())
log = logging.Logger('t', logging.DEBUG)
def setup(capacity):
    log.addHandler(RingHandler(capacity, Sink()))
"""

_lab("015", T, "Logging: keep debug context until an error", "RingHandler", """
Implement RingHandler(capacity, target), a logging.Handler subclass that holds back quiet records until something fails.
target is another logging.Handler. Records below ERROR are kept in memory, only the newest capacity of them.
When a record of level ERROR or higher arrives, pass the kept records and then that record to target.handle(), oldest
first, and forget them. A capacity of 0 keeps nothing.
""", """
import logging


class RingHandler(logging.Handler):
    def __init__(self, capacity, target):
        super().__init__()

    def emit(self, record):
        pass
""", """
import collections
import logging


class RingHandler(logging.Handler):
    def __init__(self, capacity, target):
        super().__init__()
        self.buffer = collections.deque(maxlen=capacity)
        self.target = target

    def emit(self, record):
        if record.levelno < logging.ERROR:
            self.buffer.append(record)
            return
        for held in self.buffer:
            self.target.handle(held)
        self.buffer.clear()
        self.target.handle(record)
""", [
    (_ns(_RING, "(setup(5), log.debug('a'), log.info('b'), log.error('boom'), out)[-1]"), "['a', 'b', 'boom']"),
    (_ns(_RING, "(setup(5), log.debug('a'), log.warning('w'), out)[-1]"), "[]"),
    (_ns(_RING, "(setup(2), [log.debug(str(i)) for i in range(5)], log.critical('x'), out)[-1]"), "['3', '4', 'x']"),
    (_ns(_RING, "(setup(3), log.info('a'), log.error('e1'), log.error('e2'), out)[-1]"), "['a', 'e1', 'e2']"),
    (_ns(_RING, "(setup(0), log.info('a'), log.error('e'), out)[-1]"), "['e']"),
])

_lab("025", T, "Logging: parse access log lines", "parse_access_line", """
Implement parse_access_line(line) that extracts fields from a web server access log line.
The format is: IP - USER [TIME] "METHOD PATH PROTOCOL" STATUS BYTES
Return {'ip', 'user', 'time', 'method', 'path', 'query', 'status', 'bytes'}. user is None for '-'. path excludes the
query string; query is the text after the first '?' or '' when there is none. status and bytes are ints, and a bytes
field of '-' is 0. A trailing newline is allowed. Return None for any line that does not match the format.
""", """
def parse_access_line(line):
    pass
""", """
import re

PATTERN = re.compile(r'(\\S+) - (\\S+) \\[([^\\]]+)\\] "([A-Z]+) (\\S+) [^"\\s]+" (\\d{3}) (\\d+|-)')


def parse_access_line(line):
    m = PATTERN.fullmatch(line.rstrip('\\n'))
    if not m:
        return None
    ip, user, time, method, target, status, size = m.groups()
    path, _, query = target.partition('?')
    return {'ip': ip, 'user': None if user == '-' else user, 'time': time, 'method': method, 'path': path,
            'query': query, 'status': int(status), 'bytes': 0 if size == '-' else int(size)}
""", [
    ("parse_access_line('10.0.0.1 - bob [01/Jan/2026:10:00:00 +0000] \"GET /a?x=1 HTTP/1.1\" 200 512')",
     "{'ip': '10.0.0.1', 'user': 'bob', 'time': '01/Jan/2026:10:00:00 +0000', 'method': 'GET', 'path': '/a', 'query': 'x=1', 'status': 200, 'bytes': 512}"),
    ("parse_access_line('::1 - - [t] \"DELETE /u/1 HTTP/2\" 204 -\\n')",
     "{'ip': '::1', 'user': None, 'time': 't', 'method': 'DELETE', 'path': '/u/1', 'query': '', 'status': 204, 'bytes': 0}"),
    ("parse_access_line('1.1.1.1 - - [t] \"GET /s?q=a?b HTTP/1.1\" 500 0')['query']", "'q=a?b'"),
    ("parse_access_line('garbage')", "None"),
    ("parse_access_line('1.1.1.1 - - [t] \"GET /a HTTP/1.1\" OK 5')", "None"),
    ("parse_access_line('')", "None"),
])

_FMT = """
import logging, json
def rec(msg, args=(), level=logging.INFO, **extra):
    r = logging.LogRecord('svc', level, 'f.py', 1, msg, args, None)
    r.created = 0.0
    r.__dict__.update(extra)
    return json.loads(JsonFormatter().format(r))
def failing():
    try:
        1 / 0
    except ZeroDivisionError:
        import sys
        r = logging.LogRecord('svc', 40, 'f.py', 1, 'x', (), sys.exc_info())
    r.created = 0.0
    return json.loads(JsonFormatter().format(r))
"""

_lab("035", T, "Logging: emit structured JSON records", "JsonFormatter", """
Implement JsonFormatter, a logging.Formatter subclass whose format(record) returns one line of JSON.
Keys: 'ts' (record.created as UTC 'YYYY-MM-DDTHH:MM:SSZ'), 'level' (level name), 'logger' (record name) and 'msg'
(the message with its arguments applied). If the record has an attribute 'request_id', include it under 'request_id'.
If the record carries exception info, add 'exc' with the exception type name only.
""", """
import logging


class JsonFormatter(logging.Formatter):
    def format(self, record):
        pass
""", """
import datetime
import json
import logging


class JsonFormatter(logging.Formatter):
    def format(self, record):
        stamp = datetime.datetime.fromtimestamp(record.created, datetime.timezone.utc)
        data = {'ts': stamp.strftime('%Y-%m-%dT%H:%M:%SZ'), 'level': record.levelname, 'logger': record.name,
                'msg': record.getMessage()}
        if hasattr(record, 'request_id'):
            data['request_id'] = record.request_id
        if record.exc_info:
            data['exc'] = record.exc_info[0].__name__
        return json.dumps(data)
""", [
    (_ns(_FMT, "rec('started')"), "{'ts': '1970-01-01T00:00:00Z', 'level': 'INFO', 'logger': 'svc', 'msg': 'started'}"),
    (_ns(_FMT, "rec('user %s has %d', ('al', 3))['msg']"), "'user al has 3'"),
    (_ns(_FMT, "rec('x', level=logging.ERROR, request_id='r-9')"),
     "{'ts': '1970-01-01T00:00:00Z', 'level': 'ERROR', 'logger': 'svc', 'msg': 'x', 'request_id': 'r-9'}"),
    (_ns(_FMT, "failing()['exc']"), "'ZeroDivisionError'"),
    (_ns(_FMT, "'\\n' in JsonFormatter().format(logging.LogRecord('a', 20, 'f', 1, 'two\\nlines', (), None))"), "False"),
])

_lab("045", T, "Logging: collapse repeated messages", "collapse_repeats", """
Implement collapse_repeats(records, window) that suppresses repeats of the same message within a time window.
records is a list of (timestamp, message) sorted by timestamp. The first occurrence of a message opens a window; further
occurrences with timestamp < start + window are suppressed and counted. The next occurrence at or after start + window
opens a new window. Return a list of (start, message, suppressed_count), one per window, ordered by start and, for equal
starts, by the order the windows were opened. Messages are independent of each other.
""", """
def collapse_repeats(records, window):
    pass
""", """
def collapse_repeats(records, window):
    out, current = [], {}
    for ts, message in records:
        i = current.get(message)
        if i is not None and ts < out[i][0] + window:
            out[i][2] += 1
        else:
            current[message] = len(out)
            out.append([ts, message, 0])
    return [tuple(r) for r in out]
""", [
    ("collapse_repeats([(0, 'timeout'), (1, 'timeout'), (2, 'ok'), (3, 'timeout')], 10)", "[(0, 'timeout', 2), (2, 'ok', 0)]"),
    ("collapse_repeats([], 10)", "[]"),
    ("collapse_repeats([(0, 'a'), (5, 'a'), (10, 'a')], 10)", "[(0, 'a', 1), (10, 'a', 0)]"),
    ("collapse_repeats([(0, 'a'), (6, 'a'), (12, 'a'), (13, 'a')], 10)", "[(0, 'a', 1), (12, 'a', 1)]"),
    ("collapse_repeats([(1, 'b'), (1, 'a'), (1, 'b')], 5)", "[(1, 'b', 1), (1, 'a', 0)]"),
    ("collapse_repeats([(4, 'a'), (4, 'a')], 0)", "[(4, 'a', 0), (4, 'a', 0)]"),
])

_lab("055", T, "Logging: find error bursts per minute", "noisy_minutes", """
Implement noisy_minutes(lines, threshold) that lists the minutes in which errors exceeded a threshold ratio.
Each line starts with an ISO timestamp, a space, a level and a message: '2026-03-01T10:15:30Z ERROR disk full'.
The minute is the first 16 characters. A minute is noisy when (ERROR + CRITICAL lines) / (all lines of that minute) is
greater than threshold. Return the noisy minutes sorted, as (minute, errors, total) tuples. Skip lines that have fewer
than two fields or do not start with a four-digit year.
""", """
def noisy_minutes(lines, threshold):
    pass
""", """
def noisy_minutes(lines, threshold):
    counts = {}
    for line in lines:
        parts = line.split(maxsplit=2)
        if len(parts) < 2 or not parts[0][:4].isdigit():
            continue
        c = counts.setdefault(parts[0][:16], [0, 0])
        c[0] += parts[1] in ('ERROR', 'CRITICAL')
        c[1] += 1
    return [(m, e, t) for m, (e, t) in sorted(counts.items()) if e / t > threshold]
""", [
    ("noisy_minutes(['2026-03-01T10:15:01Z ERROR x', '2026-03-01T10:15:40Z INFO y', '2026-03-01T10:16:00Z INFO z'], 0.25)",
     "[('2026-03-01T10:15', 1, 2)]"),
    ("noisy_minutes([], 0)", "[]"),
    ("noisy_minutes(['2026-03-01T10:15:01Z ERROR x', '2026-03-01T10:15:02Z INFO y'], 0.5)", "[]"),
    ("noisy_minutes(['2026-03-01T11:00:00Z CRITICAL a', 'Traceback (most recent call last):', '', '2026-03-01T09:00:00Z ERROR b'], 0.9)",
     "[('2026-03-01T09:00', 1, 1), ('2026-03-01T11:00', 1, 1)]"),
    ("noisy_minutes(['2026-03-01T10:15:01Z INFO retry after ERROR'], 0)", "[]"),
])

_FILT = """
import logging
def run(msg, *args):
    r = logging.LogRecord('s', 20, 'f', 1, msg, args, None)
    kept = MaskFilter().filter(r)
    return bool(kept), r.getMessage()
"""

_lab("065", T, "Logging: mask secrets before they are written", "MaskFilter", """
Implement MaskFilter, a logging.Filter subclass that removes secrets from every record.
filter(record) rewrites the final message (arguments already applied), clears record.args and returns True.
In the text, replace the value after 'password=', 'token=' or 'api_key=' (any letter case, value = the following
non-space characters up to a comma or '&') with '***'. Replace any run of 16 digits with '****' followed by its last
four digits. Everything else is unchanged.
""", """
import logging


class MaskFilter(logging.Filter):
    def filter(self, record):
        pass
""", """
import logging
import re


class MaskFilter(logging.Filter):
    def filter(self, record):
        text = record.getMessage()
        text = re.sub(r'(?i)\\b(password|token|api_key)=[^\\s,&]+', r'\\1=***', text)
        text = re.sub(r'(?<!\\d)\\d{12}(\\d{4})(?!\\d)', r'****\\1', text)
        record.msg, record.args = text, ()
        return True
""", [
    (_ns(_FILT, "run('login password=%s ok', 'hunter2')"), "(True, 'login password=*** ok')"),
    (_ns(_FILT, "run('/x?Token=abc&page=2')[1]"), "'/x?Token=***&page=2'"),
    (_ns(_FILT, "run('api_key=k1,token=k2 done')[1]"), "'api_key=***,token=*** done'"),
    (_ns(_FILT, "run('card %s charged', '4111111111111234')[1]"), "'card ****1234 charged'"),
    (_ns(_FILT, "run('order 12345678901234567 has 100% stock')[1]"), "'order 12345678901234567 has 100% stock'"),
])

_lab("075", T, "Logging: reassemble multi-line tracebacks", "group_records", """
Implement group_records(lines) that joins continuation lines to the log record they belong to.
A new record starts at a line that begins with a date in the form YYYY-MM-DD. Every other line (stack frames, blank
lines, wrapped text) belongs to the record before it. Return a list of records, each the record's lines joined with
'\\n', with trailing newlines of each input line removed and trailing blank lines of a record removed.
Lines that appear before the first dated line are discarded.
""", """
def group_records(lines):
    pass
""", """
import re


def group_records(lines):
    records = []
    for line in lines:
        line = line.rstrip('\\n')
        if re.match(r'\\d{4}-\\d{2}-\\d{2}', line):
            records.append([line])
        elif records:
            records[-1].append(line)
    return ['\\n'.join(r).rstrip('\\n') for r in records]
""", [
    ("group_records(['2026-01-01 ERROR boom', 'Traceback:', '  File x', '2026-01-02 INFO ok'])",
     "['2026-01-01 ERROR boom\\nTraceback:\\n  File x', '2026-01-02 INFO ok']"),
    ("group_records([])", "[]"),
    ("group_records(['  orphan', '2026-01-01 a\\n'])", "['2026-01-01 a']"),
    ("group_records(['2026-01-01 a\\n', '\\n', 'b\\n', '\\n', '\\n'])", "['2026-01-01 a\\n\\nb']"),
    ("group_records(['2026-01-01 a', '2026 is not a date', '  2026-01-02 indented'])",
     "['2026-01-01 a\\n2026 is not a date\\n  2026-01-02 indented']"),
])

# --- Virtual environments and dependencies -----------------------------------
T = "learn-venv"

_lab("011", T, "venv: read pyvenv.cfg", "parse_pyvenv_cfg", """
Implement parse_pyvenv_cfg(text) that reads the pyvenv.cfg file of a virtual environment.
Each setting is a line 'key = value'. Return a dict. Keys are lower-cased; keys and values are stripped of spaces.
Split at the first '=' only. Lines without '=' are ignored. The value of 'include-system-site-packages' becomes a bool:
True only when it equals 'true' in any letter case.
""", """
def parse_pyvenv_cfg(text):
    pass
""", """
def parse_pyvenv_cfg(text):
    out = {}
    for line in text.splitlines():
        key, eq, value = line.partition('=')
        if eq:
            out[key.strip().lower()] = value.strip()
    if 'include-system-site-packages' in out:
        out['include-system-site-packages'] = out['include-system-site-packages'].lower() == 'true'
    return out
""", [
    ("parse_pyvenv_cfg('home = /usr/bin\\nversion = 3.12.1\\n')", "{'home': '/usr/bin', 'version': '3.12.1'}"),
    ("parse_pyvenv_cfg('include-system-site-packages = false')", "{'include-system-site-packages': False}"),
    ("parse_pyvenv_cfg('Include-System-Site-Packages=TRUE')", "{'include-system-site-packages': True}"),
    ("parse_pyvenv_cfg('command = python -m venv --prompt=a x')", "{'command': 'python -m venv --prompt=a x'}"),
    ("parse_pyvenv_cfg('\\njunk line\\n')", "{}"),
])

_lab("021", T, "venv: detect the active environment", "active_env", """
Implement active_env(prefix, base_prefix, environ) that says which kind of Python environment is running.
Return ('venv', name) when prefix differs from base_prefix. Otherwise, when environ has a non-empty CONDA_PREFIX,
return ('conda', name). Otherwise return ('system', None). name is the last part of the environment's path (prefix for
venv, CONDA_PREFIX for conda), ignoring a trailing slash. A VIRTUAL_ENV variable alone does not count, because it only
says what a shell activated, not what this interpreter is.
""", """
def active_env(prefix, base_prefix, environ):
    pass
""", """
def active_env(prefix, base_prefix, environ):
    def name(path):
        return path.rstrip('/').rsplit('/', 1)[-1]

    if prefix != base_prefix:
        return 'venv', name(prefix)
    if environ.get('CONDA_PREFIX'):
        return 'conda', name(environ['CONDA_PREFIX'])
    return 'system', None
""", [
    ("active_env('/app/.venv', '/usr', {})", "('venv', '.venv')"),
    ("active_env('/usr', '/usr', {})", "('system', None)"),
    ("active_env('/usr', '/usr', {'VIRTUAL_ENV': '/app/.venv'})", "('system', None)"),
    ("active_env('/opt/c', '/opt/c', {'CONDA_PREFIX': '/opt/c/envs/ml/'})", "('conda', 'ml')"),
    ("active_env('/srv/env/', '/usr', {'CONDA_PREFIX': '/opt/c'})", "('venv', 'env')"),
    ("active_env('/usr', '/usr', {'CONDA_PREFIX': ''})", "('system', None)"),
])

_lab("031", T, "venv: compute the environment after activation", "activate_env", """
Implement activate_env(environ, venv) that returns the variables as they would be after activating a virtual environment.
Return a new dict: VIRTUAL_ENV is venv, PATH starts with venv + '/bin' followed by the old entries (separated by ':'),
and PYTHONHOME is removed. Remove other occurrences of venv/bin from the old PATH, and if VIRTUAL_ENV was already set,
remove that old environment's bin directory too. Empty PATH entries are dropped. Do not modify environ.
""", """
def activate_env(environ, venv):
    pass
""", """
def activate_env(environ, venv):
    out = dict(environ)
    drop = {venv + '/bin', ''}
    if environ.get('VIRTUAL_ENV'):
        drop.add(environ['VIRTUAL_ENV'] + '/bin')
    entries = [p for p in environ.get('PATH', '').split(':') if p not in drop]
    out['PATH'] = ':'.join([venv + '/bin'] + entries)
    out['VIRTUAL_ENV'] = venv
    out.pop('PYTHONHOME', None)
    return out
""", [
    ("activate_env({'PATH': '/usr/bin:/bin'}, '/p/.venv')", "{'PATH': '/p/.venv/bin:/usr/bin:/bin', 'VIRTUAL_ENV': '/p/.venv'}"),
    ("activate_env({}, '/v')", "{'PATH': '/v/bin', 'VIRTUAL_ENV': '/v'}"),
    ("activate_env({'PATH': '/old/bin:/bin', 'VIRTUAL_ENV': '/old', 'PYTHONHOME': '/x', 'HOME': '/h'}, '/new')",
     "{'PATH': '/new/bin:/bin', 'VIRTUAL_ENV': '/new', 'HOME': '/h'}"),
    ("activate_env({'PATH': '/bin::/v/bin'}, '/v')['PATH']", "'/v/bin:/bin'"),
    ("(lambda e: (activate_env(e, '/v'), e)[1])({'PATH': '/bin'})", "{'PATH': '/bin'}"),
])

_lab("041", T, "pip: read pinned requirements", "read_pins", """
Implement read_pins(text) that collects the exact pins from a requirements file.
Return (pins, unpinned). A pinned line has the form name==version (spaces around '==' allowed, extras such as
name[security] allowed and not part of the name); pins maps the lower-cased name to the version. Every other
requirement goes to unpinned as its stripped text, in file order. Ignore blank lines, comments (a '#' at the start or
after whitespace), option lines starting with '-', and any environment marker after ';'.
""", """
def read_pins(text):
    pass
""", """
import re


def read_pins(text):
    pins, unpinned = {}, []
    for raw in text.splitlines():
        line = re.split(r'(?:^|\\s)#', raw)[0].split(';')[0].strip()
        if not line or line.startswith('-'):
            continue
        m = re.fullmatch(r'([A-Za-z0-9._-]+)(?:\\[[^\\]]*\\])?\\s*==\\s*([A-Za-z0-9.+!_-]+)', line)
        if m:
            pins[m.group(1).lower()] = m.group(2)
        else:
            unpinned.append(line)
    return pins, unpinned
""", [
    ("read_pins('Django==5.0.1\\nrequests>=2\\n')", "({'django': '5.0.1'}, ['requests>=2'])"),
    ("read_pins('')", "({}, [])"),
    ("read_pins('# base\\n-r other.txt\\n\\n  flask == 3.0  # web\\n')", "({'flask': '3.0'}, [])"),
    ("read_pins('requests[security]==2.31.0 ; python_version > \"3.8\"')", "({'requests': '2.31.0'}, [])"),
    ("read_pins('pkg @ https://example.invalid/p.tar.gz#sha256=ab\\nnumpy')",
     "({}, ['pkg @ https://example.invalid/p.tar.gz#sha256=ab', 'numpy'])"),
])

_lab("051", T, "venv: locate site-packages", "site_packages", """
Implement site_packages(venv, version, platform) that returns the site-packages directory of a virtual environment.
version is a string such as '3.12' or '3.12.4'; only major and minor are used. When platform starts with 'win' the
result is venv\\Lib\\site-packages (backslashes), otherwise venv/lib/pythonX.Y/site-packages. A trailing slash or
backslash on venv is ignored. A version without at least a numeric major and minor raises ValueError.
""", """
def site_packages(venv, version, platform):
    pass
""", """
def site_packages(venv, version, platform):
    parts = version.split('.')
    if len(parts) < 2 or not (parts[0].isdigit() and parts[1].isdigit()):
        raise ValueError(version)
    venv = venv.rstrip('/\\\\')
    if platform.startswith('win'):
        return venv + '\\\\Lib\\\\site-packages'
    return f'{venv}/lib/python{parts[0]}.{parts[1]}/site-packages'
""", [
    ("site_packages('/app/.venv', '3.12.4', 'linux')", "'/app/.venv/lib/python3.12/site-packages'"),
    ("site_packages('C:\\\\env\\\\', '3.11', 'win32')", "'C:\\\\env\\\\Lib\\\\site-packages'"),
    ("site_packages('/v/', '3.9', 'darwin')", "'/v/lib/python3.9/site-packages'"),
    (_raises("ValueError", "site_packages, '/v', '3', 'linux'"), "None"),
    (_raises("ValueError", "site_packages, '/v', 'three.ten', 'linux'"), "None"),
])

_lab("061", T, "pip: compare two freeze outputs", "diff_freeze", """
Implement diff_freeze(before, after) that reports what changed between two 'pip freeze' outputs.
Each non-blank line of the form name==version is a package; other lines are ignored. Package names compare
case-insensitively and '-', '_' and '.' are equivalent; report names lower-cased with '-'. Return
{'added': {name: version}, 'removed': {name: version}, 'changed': {name: (old, new)}}.
""", """
def diff_freeze(before, after):
    pass
""", """
import re


def diff_freeze(before, after):
    def load(text):
        out = {}
        for line in text.splitlines():
            name, sep, version = line.strip().partition('==')
            if sep:
                out[re.sub(r'[-_.]+', '-', name.lower())] = version
        return out

    a, b = load(before), load(after)
    return {'added': {k: v for k, v in b.items() if k not in a},
            'removed': {k: v for k, v in a.items() if k not in b},
            'changed': {k: (a[k], b[k]) for k in a.keys() & b.keys() if a[k] != b[k]}}
""", [
    ("diff_freeze('six==1.0\\nidna==3.0', 'six==1.1\\nrich==13.0')",
     "{'added': {'rich': '13.0'}, 'removed': {'idna': '3.0'}, 'changed': {'six': ('1.0', '1.1')}}"),
    ("diff_freeze('', '')", "{'added': {}, 'removed': {}, 'changed': {}}"),
    ("diff_freeze('Typing_Extensions==4.0', 'typing-extensions==4.0')", "{'added': {}, 'removed': {}, 'changed': {}}"),
    ("diff_freeze('zope.interface==5', 'Zope-Interface==6')['changed']", "{'zope-interface': ('5', '6')}"),
    ("diff_freeze('# x\\n-e git+https://x\\n', 'a==1\\n')", "{'added': {'a': '1'}, 'removed': {}, 'changed': {}}"),
])

_lab("071", T, "Dependencies: flag conflicting duplicate pins", "conflicting_pins", """
Implement conflicting_pins(files) that finds packages pinned to different versions across requirements files.
files maps a file name to a list of (package, version) pins. Package names compare as PyPI does: lower-cased, with any
run of '-', '_' or '.' treated as one '-'. Return {name: {version: [file names]}} only for packages with two or more
distinct versions, using the normalised name. File name lists are sorted and contain no repeats.
""", """
def conflicting_pins(files):
    pass
""", """
import re


def conflicting_pins(files):
    seen = {}
    for filename, pins in files.items():
        for package, version in pins:
            name = re.sub(r'[-_.]+', '-', package).lower()
            seen.setdefault(name, {}).setdefault(version, set()).add(filename)
    return {n: {v: sorted(f) for v, f in vs.items()} for n, vs in seen.items() if len(vs) > 1}
""", [
    ("conflicting_pins({'base.txt': [('six', '1.0')], 'dev.txt': [('Six', '1.1')]})",
     "{'six': {'1.0': ['base.txt'], '1.1': ['dev.txt']}}"),
    ("conflicting_pins({})", "{}"),
    ("conflicting_pins({'a': [('x', '1')], 'b': [('x', '1')]})", "{}"),
    ("conflicting_pins({'b': [('py__yaml', '6')], 'a': [('py-yaml', '6'), ('PY.YAML', '5')]})",
     "{'py-yaml': {'6': ['a', 'b'], '5': ['a']}}"),
    ("conflicting_pins({'a': [('q', '1'), ('q', '1'), ('q', '2')]})", "{'q': {'1': ['a'], '2': ['a']}}"),
])

_lab("081", T, "venv: build the create command", "venv_command", """
Implement venv_command(python, target, system_site=False, prompt=None, upgrade_deps=False) that returns the argument
list for creating a virtual environment. The result is [python, '-m', 'venv'], followed in this order by
'--system-site-packages' if system_site, '--prompt' and the prompt if prompt is not None, '--upgrade-deps' if
upgrade_deps, and finally target. Never build a shell string: each value stays one list item. An empty target or one
starting with '-' raises ValueError.
""", """
def venv_command(python, target, system_site=False, prompt=None, upgrade_deps=False):
    pass
""", """
def venv_command(python, target, system_site=False, prompt=None, upgrade_deps=False):
    if not target or target.startswith('-'):
        raise ValueError('bad target')
    cmd = [python, '-m', 'venv']
    if system_site:
        cmd.append('--system-site-packages')
    if prompt is not None:
        cmd += ['--prompt', prompt]
    if upgrade_deps:
        cmd.append('--upgrade-deps')
    return cmd + [target]
""", [
    ("venv_command('python3', '.venv')", "['python3', '-m', 'venv', '.venv']"),
    ("venv_command('/usr/bin/python3.12', 'my env', True, 'api dev', True)",
     "['/usr/bin/python3.12', '-m', 'venv', '--system-site-packages', '--prompt', 'api dev', '--upgrade-deps', 'my env']"),
    ("venv_command('py', 'v', prompt='')", "['py', '-m', 'venv', '--prompt', '', 'v']"),
    (_raises("ValueError", "venv_command, 'python3', ''"), "None"),
    (_raises("ValueError", "venv_command, 'python3', '--clear'"), "None"),
])

# --- Testing -----------------------------------------------------------------
T = "troubleshoot-testing"

_lab("014", T, "Testing: fix the float comparison helper", "close_enough", """
Implement close_enough(a, b, rel=1e-9, abs_tol=1e-12) correctly: it is the float assertion of a test suite and it is wrong.
It returns True when abs(a - b) <= max(rel * max(abs(a), abs(b)), abs_tol). a and b may also be lists or tuples, which
are close only if they have the same length and every pair is close (recursively); a sequence is never close to a
number. Equal infinities are close, and NaN is close only to NaN.
""", """
def close_enough(a, b, rel=1e-9, abs_tol=1e-12):
    return round(a, 2) == round(b, 2)
""", """
import math


def close_enough(a, b, rel=1e-9, abs_tol=1e-12):
    seq = (list, tuple)
    if isinstance(a, seq) or isinstance(b, seq):
        return (isinstance(a, seq) and isinstance(b, seq) and len(a) == len(b)
                and all(close_enough(x, y, rel, abs_tol) for x, y in zip(a, b)))
    if math.isnan(a) or math.isnan(b):
        return math.isnan(a) and math.isnan(b)
    return math.isclose(a, b, rel_tol=rel, abs_tol=abs_tol)
""", [
    ("close_enough(0.1 + 0.2, 0.3)", "True"),
    ("close_enough(1.001, 1.002)", "False"),
    ("close_enough(1e12, 1e12 + 1)", "True"),
    ("close_enough([1.0, (2.0, float('nan'))], (1.0, [2.0, float('nan')]))", "True"),
    ("(close_enough([1], [1, 2]), close_enough([1], 1))", "(False, False)"),
    ("(close_enough(float('inf'), float('inf')), close_enough(float('inf'), 1e308))", "(True, False)"),
    ("close_enough(100, 101, rel=0.02)", "True"),
])

_lab("024", T, "Testing: show where two structures differ", "diff_paths", """
Implement diff_paths(expected, actual) correctly so a failing assertion names every differing location.
Return a sorted list of path strings. The root is '$'; a dict key adds '.key', a list index adds '[i]'. Compare dicts
key by key and lists index by index; a key or index present on one side only is reported at its own path. Values of
different types differ (1, 1.0 and True are all different). Equal structures give []. Dict keys are strings.
""", """
def diff_paths(expected, actual):
    return [] if expected == actual else ['$']
""", """
def diff_paths(expected, actual, path='$'):
    if type(expected) is not type(actual):
        return [path]
    out = []
    if isinstance(expected, dict):
        for key in expected.keys() | actual.keys():
            child = f'{path}.{key}'
            if key in expected and key in actual:
                out += diff_paths(expected[key], actual[key], child)
            else:
                out.append(child)
    elif isinstance(expected, list):
        for i in range(max(len(expected), len(actual))):
            child = f'{path}[{i}]'
            if i < len(expected) and i < len(actual):
                out += diff_paths(expected[i], actual[i], child)
            else:
                out.append(child)
    elif expected != actual:
        out.append(path)
    return sorted(out)
""", [
    ("diff_paths({'a': 1, 'b': [1, 2]}, {'a': 2, 'b': [1, 2, 3]})", "['$.a', '$.b[2]']"),
    ("diff_paths([{'x': None}], [{'x': None}])", "[]"),
    ("diff_paths(1, True)", "['$']"),
    ("diff_paths({'n': 1.0}, {'n': 1})", "['$.n']"),
    ("diff_paths({'z': 1, 'a': {'b': 2}}, {'a': {'c': 2}})", "['$.a.b', '$.a.c', '$.z']"),
    ("diff_paths([1], {'0': 1})", "['$']"),
])

_lab("034", T, "Testing: fix the fake clock", "FakeClock", """
Implement FakeClock(start=0.0) correctly so time-dependent code can be tested without waiting.
now() returns the current fake time. call_at(when, func) schedules func() to run at that time. advance(seconds) moves
time forward and runs every callback due at or before the new time, in order of their time (ties: in the order they
were scheduled). While a callback runs, now() returns its scheduled time, and callbacks it schedules run in the same
advance if they are due. Each callback runs once. A negative advance raises ValueError.
""", """
class FakeClock:
    queue = []

    def __init__(self, start=0.0):
        self.time = start

    def now(self):
        return self.time

    def call_at(self, when, func):
        self.queue.append((when, func))

    def advance(self, seconds):
        self.time += seconds
        for when, func in self.queue:
            if when < self.time:
                func()
""", """
class FakeClock:
    def __init__(self, start=0.0):
        self.time = start
        self.queue = []

    def now(self):
        return self.time

    def call_at(self, when, func):
        self.queue.append((when, func))

    def advance(self, seconds):
        if seconds < 0:
            raise ValueError('cannot go backwards')
        target = self.time + seconds
        while True:
            due = [i for i, (when, _) in enumerate(self.queue) if when <= target]
            if not due:
                break
            i = min(due, key=lambda i: (self.queue[i][0], i))
            when, func = self.queue.pop(i)
            self.time = max(self.time, when)
            func()
        self.time = target
""", [
    (_ns("c = FakeClock()\nlog = []\nc.call_at(5, lambda: log.append('b'))\nc.call_at(2, lambda: log.append('a'))\nc.advance(5)",
         "(log, c.now())"), "(['a', 'b'], 5)"),
    (_ns("c = FakeClock(10)\nlog = []\nc.call_at(12, lambda: log.append(c.now()))\nc.advance(1)\nfirst = list(log)\nc.advance(9)\nc.advance(9)",
         "(first, log, c.now())"), "([], [12], 29)"),
    (_ns("c = FakeClock()\nlog = []\ndef tick():\n    log.append(c.now())\n    c.call_at(c.now() + 2, tick)\nc.call_at(2, tick)\nc.advance(7)", "log"),
     "[2, 4, 6]"),
    (_ns("a = FakeClock()\nb = FakeClock()\nlog = []\na.call_at(1, lambda: log.append('a'))\nb.advance(5)", "log"), "[]"),
    (_ns("c = FakeClock()\nlog = []\nfor x in 'xy':\n    c.call_at(1, lambda x=x: log.append(x))\nc.advance(1)", "log"), "['x', 'y']"),
    (_raises("ValueError", "FakeClock().advance, -1"), "None"),
])

_SUITE = """
log = []
def test_ok():
    log.append('ok')
def test_fail():
    assert 1 == 2, 'numbers differ'
def test_error():
    raise KeyError('k')
def helper():
    log.append('helper')
"""

_lab("044", T, "Testing: fix the mini test runner", "run_tests", """
Implement run_tests(namespace) correctly: the current runner stops at the first failure and runs things that are not tests.
namespace is a dict of names to objects. Run every callable whose name starts with 'test_', in alphabetical order.
Return {'passed': [names], 'failed': [(name, message)], 'errors': [(name, exception type name)]}. An AssertionError is
a failure (message is str(exception)); any other Exception is an error. KeyboardInterrupt and SystemExit must not be
swallowed. Non-callables are ignored.
""", """
def run_tests(namespace):
    passed = []
    for name, obj in namespace.items():
        if 'test' in name:
            obj()
            passed.append(name)
    return {'passed': passed, 'failed': [], 'errors': []}
""", """
def run_tests(namespace):
    result = {'passed': [], 'failed': [], 'errors': []}
    for name in sorted(namespace):
        obj = namespace[name]
        if not name.startswith('test_') or not callable(obj):
            continue
        try:
            obj()
        except AssertionError as exc:
            result['failed'].append((name, str(exc)))
        except Exception as exc:
            result['errors'].append((name, type(exc).__name__))
        else:
            result['passed'].append(name)
    return result
""", [
    (_ns(_SUITE, "run_tests({'test_ok': test_ok, 'test_fail': test_fail})"),
     "{'passed': ['test_ok'], 'failed': [('test_fail', 'numbers differ')], 'errors': []}"),
    (_ns(_SUITE, "run_tests({'test_error': test_error, 'test_ok': test_ok})"),
     "{'passed': ['test_ok'], 'failed': [], 'errors': [('test_error', 'KeyError')]}"),
    (_ns(_SUITE, "(run_tests({'helper': helper, 'latest': helper, 'test_data': [1]})['passed'], log)"), "([], [])"),
    (_ns(_SUITE, "run_tests({'test_b': test_ok, 'test_a': test_ok})['passed']"), "['test_a', 'test_b']"),
    (_ns("def test_quit():\n    raise SystemExit(1)", "__import__('unittest').TestCase().assertRaises(SystemExit, run_tests, {'test_quit': test_quit})"), "None"),
])

_lab("054", T, "Testing: fix the call spy", "Spy", """
Implement Spy(return_value=None, side_effect=None) correctly: a test double whose recorded calls leak between instances.
Calling a spy records (args, kwargs) in its calls list and returns return_value. side_effect may be an exception
instance, which is recorded and then raised; a list, whose items are used one per call (raise exception instances,
return the others) and which raises IndexError when used up; or None. The caller's list must not be modified.
assert_called_once_with(*args, **kwargs) raises AssertionError unless there was exactly one call with those arguments.
""", """
class Spy:
    calls = []

    def __init__(self, return_value=None, side_effect=None):
        self.return_value = return_value

    def __call__(self, *args):
        self.calls.append((args, {}))
        return self.return_value

    def assert_called_once_with(self, *args, **kwargs):
        assert (args, kwargs) in self.calls
""", """
class Spy:
    def __init__(self, return_value=None, side_effect=None):
        self.return_value = return_value
        self.side_effect = list(side_effect) if isinstance(side_effect, list) else side_effect
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        effect = self.side_effect
        if isinstance(effect, list):
            effect = effect.pop(0)
            if not isinstance(effect, BaseException):
                return effect
        if isinstance(effect, BaseException):
            raise effect
        return self.return_value

    def assert_called_once_with(self, *args, **kwargs):
        assert self.calls == [(args, kwargs)], self.calls
""", [
    (_ns("s = Spy(7)\nr = s(1, k=2)", "(r, s.calls)"), "(7, [((1,), {'k': 2})])"),
    (_ns("a = Spy()\nb = Spy()\na(1)", "b.calls"), "[]"),
    (_ns("items = [1, 2]\ns = Spy(side_effect=items)\ngot = [s(), s()]", "(got, items, __import__('unittest').TestCase().assertRaises(IndexError, s))"),
     "([1, 2], [1, 2], None)"),
    (_ns("s = Spy(side_effect=OSError('down'))", "(__import__('unittest').TestCase().assertRaises(OSError, s, 'x'), len(s.calls))[1]"), "1"),
    (_ns("s = Spy(side_effect=[ValueError(), 'ok'])", "(__import__('unittest').TestCase().assertRaises(ValueError, s), s())[1]"), "'ok'"),
    (_ns("s = Spy()\ns(1)\ns(1)", "__import__('unittest').TestCase().assertRaises(AssertionError, s.assert_called_once_with, 1)"), "None"),
    (_ns("s = Spy()\ns(1, a=2)", "s.assert_called_once_with(1, a=2)"), "None"),
])

_lab("064", T, "Testing: fix test parameter expansion", "expand_cases", """
Implement expand_cases(params) correctly: it should build every combination of parameter values, but it pairs them up.
params maps a parameter name to a list of values. Return a list of (case_id, kwargs) for the full cartesian product.
Parameters are taken in alphabetical order of name, and the last one varies fastest. case_id is 'name=value' parts
joined by ',', using repr(value). An empty params dict gives one case ('', {}); a parameter with no values gives [].
""", """
def expand_cases(params):
    out = []
    for values in zip(*params.values()):
        kwargs = dict(zip(params, values))
        out.append((str(values), kwargs))
    return out
""", """
import itertools


def expand_cases(params):
    names = sorted(params)
    out = []
    for values in itertools.product(*(params[n] for n in names)):
        out.append((','.join(f'{n}={v!r}' for n, v in zip(names, values)), dict(zip(names, values))))
    return out
""", [
    ("[c[0] for c in expand_cases({'db': ['pg', 'lite'], 'n': [1, 2]})]",
     "[\"db='pg',n=1\", \"db='pg',n=2\", \"db='lite',n=1\", \"db='lite',n=2\"]"),
    ("expand_cases({})", "[('', {})]"),
    ("expand_cases({'a': [1, 2], 'b': []})", "[]"),
    ("expand_cases({'z': [True], 'a': [None]})", "[('a=None,z=True', {'a': None, 'z': True})]"),
    ("len(expand_cases({'a': [1, 2, 3], 'b': [1], 'c': [1, 2]}))", "6"),
])

_lab("074", T, "Testing: stabilise snapshot output", "scrub_snapshot", """
Implement scrub_snapshot(text) correctly so snapshot tests stop failing on values that change between runs.
Replace every UUID (8-4-4-4-12 hex digits, any case) with '<uuid:N>' and every ISO timestamp
(YYYY-MM-DDTHH:MM:SS with optional fraction and optional 'Z' or +HH:MM offset) with '<time>'. N numbers distinct UUIDs
from 1 in order of first appearance, and the same UUID (ignoring case) keeps its number. Leave all other text,
including plain dates, unchanged.
""", """
import re


def scrub_snapshot(text):
    return re.sub(r'[0-9a-f-]{36}', '<uuid>', text)
""", """
import re

UUID = re.compile(r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}')
TIME = re.compile(r'\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}(?:\\.\\d+)?(?:Z|[+-]\\d{2}:\\d{2})?')


def scrub_snapshot(text):
    seen = {}

    def number(match):
        return f"<uuid:{seen.setdefault(match.group().lower(), len(seen) + 1)}>"

    return TIME.sub('<time>', UUID.sub(number, text))
""", [
    ("scrub_snapshot('id=123e4567-e89b-12d3-a456-426614174000 at 2026-01-02T03:04:05Z')", "'id=<uuid:1> at <time>'"),
    ("scrub_snapshot('aaaaaaaa-0000-0000-0000-000000000000 bbbbbbbb-0000-0000-0000-000000000000 AAAAAAAA-0000-0000-0000-000000000000')",
     "'<uuid:1> <uuid:2> <uuid:1>'"),
    ("scrub_snapshot('2026-01-02T03:04:05.123456+05:30,2026-01-02T03:04:05')", "'<time>,<time>'"),
    ("scrub_snapshot('due 2026-01-02, rule ------------------------------------')",
     "'due 2026-01-02, rule ------------------------------------'"),
    ("scrub_snapshot('')", "''"),
])

_lab("084", T, "CI: fix unbalanced test shards", "shard_tests", """
Implement shard_tests(durations, shards) correctly so parallel CI jobs finish at about the same time.
durations maps a test name to seconds. Place tests one by one, longest first (ties: by name), each into the shard with
the smallest total so far (ties: lowest shard index). Return a list of shards lists of test names, each sorted
alphabetically. Shards may be empty. shards below 1 raises ValueError.
""", """
def shard_tests(durations, shards):
    names = sorted(durations)
    return [names[i::shards] for i in range(shards)]
""", """
def shard_tests(durations, shards):
    if shards < 1:
        raise ValueError('shards must be positive')
    out = [[] for _ in range(shards)]
    totals = [0] * shards
    for name in sorted(durations, key=lambda n: (-durations[n], n)):
        i = totals.index(min(totals))
        out[i].append(name)
        totals[i] += durations[name]
    return [sorted(s) for s in out]
""", [
    ("shard_tests({'a': 1, 'b': 9, 'c': 4, 'd': 4}, 2)", "[['b'], ['a', 'c', 'd']]"),
    ("shard_tests({}, 3)", "[[], [], []]"),
    ("shard_tests({'x': 5}, 2)", "[['x'], []]"),
    ("shard_tests({'a': 2, 'b': 2, 'c': 2, 'd': 2, 'e': 2}, 3)", "[['a', 'd'], ['b', 'e'], ['c']]"),
    ("shard_tests({'slow': 100, 'm': 3, 'n': 3, 'o': 3}, 2)", "[['slow'], ['m', 'n', 'o']]"),
    (_raises("ValueError", "shard_tests, {'a': 1}, 0"), "None"),
])

# --- Async -------------------------------------------------------------------
T = "backup-async"

_JOBS = """
import asyncio
active = [0, 0]
log = []
async def job(value, delay=0.01):
    active[0] += 1
    active[1] = max(active)
    try:
        await asyncio.sleep(delay)
    except asyncio.CancelledError:
        log.append(('cancelled', value))
        raise
    finally:
        active[0] -= 1
    return value
async def boom(name, delay=0):
    await asyncio.sleep(delay)
    raise OSError(name)
run = asyncio.run
"""

_lab("019", T, "asyncio: fix unbounded concurrent backups", "backup_all", """
Implement backup_all(hosts, backup, limit) correctly: it must back up hosts concurrently but never more than limit at once.
backup is an async function taking a host. Return the results in the order of hosts. The current version ignores limit
and overloads the storage server. An empty list returns [].
""", """
import asyncio


async def backup_all(hosts, backup, limit):
    return await asyncio.gather(*(backup(h) for h in hosts))
""", """
import asyncio


async def backup_all(hosts, backup, limit):
    gate = asyncio.Semaphore(limit)

    async def one(host):
        async with gate:
            return await backup(host)

    return await asyncio.gather(*(one(h) for h in hosts))
""", [
    (_ns(_JOBS, "(run(backup_all(['a', 'b', 'c'], job, 2)), active[1])"), "(['a', 'b', 'c'], 2)"),
    (_ns(_JOBS, "(run(backup_all(list(range(10)), job, 4)), active[1])"), "([0, 1, 2, 3, 4, 5, 6, 7, 8, 9], 4)"),
    (_ns(_JOBS, "run(backup_all([], job, 3))"), "[]"),
    (_ns(_JOBS, "(run(backup_all([1, 2, 3], job, 1)), active[1])"), "([1, 2, 3], 1)"),
    (_ns(_JOBS, "run(backup_all([3, 1], lambda h: job(h, h / 100), 2))"), "[3, 1]"),
])

_lab("029", T, "asyncio: fix a hanging status poll", "poll_all", """
Implement poll_all(checks, timeout) correctly so one stuck host cannot hang the whole status report.
checks maps a name to an awaitable. Run them all concurrently and give each timeout seconds. Return {name: result}
with the string 'timeout' for checks that did not finish in time (they must be cancelled). Other exceptions propagate.
""", """
async def poll_all(checks, timeout):
    results = {}
    for name, check in checks.items():
        results[name] = await check
    return results
""", """
import asyncio


async def poll_all(checks, timeout):
    async def one(check):
        try:
            return await asyncio.wait_for(check, timeout)
        except asyncio.TimeoutError:
            return 'timeout'

    values = await asyncio.gather(*(one(c) for c in checks.values()))
    return dict(zip(checks, values))
""", [
    (_ns(_JOBS, "run(poll_all({'a': job(1), 'b': job(2, 30)}, 0.2))"), "{'a': 1, 'b': 'timeout'}"),
    (_ns(_JOBS, "(run(poll_all({'b': job('b', 30)}, 0.05)), log)"), "({'b': 'timeout'}, [('cancelled', 'b')])"),
    (_ns(_JOBS, "(run(poll_all({i: job(i, 0.05) for i in range(5)}, 1)), active[1])"), "({0: 0, 1: 1, 2: 2, 3: 3, 4: 4}, 5)"),
    (_ns(_JOBS, "run(poll_all({}, 1))"), "{}"),
    (_ns(_JOBS, "__import__('unittest').TestCase().assertRaises(OSError, run, poll_all({'a': boom('x')}, 1))"), "None"),
])

_lab("039", T, "asyncio: fix lost results after one failure", "collect_outcomes", """
Implement collect_outcomes(jobs) correctly: one failed upload currently throws away the results of all the others.
jobs is a list of awaitables. Run them concurrently, wait for all of them and return a list in the same order of
('ok', result) or ('error', 'ExceptionType: message').
""", """
import asyncio


async def collect_outcomes(jobs):
    results = await asyncio.gather(*jobs)
    return [('ok', r) for r in results]
""", """
import asyncio


async def collect_outcomes(jobs):
    results = await asyncio.gather(*jobs, return_exceptions=True)
    return [('error', f'{type(r).__name__}: {r}') if isinstance(r, BaseException) else ('ok', r) for r in results]
""", [
    (_ns(_JOBS, "run(collect_outcomes([job(1), boom('s3'), job(3)]))"), "[('ok', 1), ('error', 'OSError: s3'), ('ok', 3)]"),
    (_ns(_JOBS, "run(collect_outcomes([]))"), "[]"),
    (_ns(_JOBS, "run(collect_outcomes([boom('a', 0.02), boom('b')]))"), "[('error', 'OSError: a'), ('error', 'OSError: b')]"),
    (_ns(_JOBS, "(run(collect_outcomes([boom('x'), job('slow', 0.05)]))[1], log)"), "(('ok', 'slow'), [])"),
    (_ns(_JOBS, "(run(collect_outcomes([job(i) for i in range(4)])), active[1])[1]"), "4"),
])

_FLAKY = """
import asyncio
waits, calls = [], []
async def sleep(s):
    waits.append(s)
def flaky(failures, exc=OSError):
    async def op():
        calls.append(1)
        if len(calls) <= failures:
            raise exc(len(calls))
        return 'done'
    return op
"""

_lab("049", T, "asyncio: fix the retry backoff", "retry_backoff", """
Implement retry_backoff(op, retries, base, sleep) correctly: the current version never awaits and retries the wrong way.
op is an async function without arguments and sleep is an async function taking seconds. Await op(); on OSError, await
sleep(delay) and try again, at most retries more times. The delays are base, 2*base, 4*base, ... . Return op's result.
When the last try fails, raise its exception without sleeping again. Other exceptions propagate at once.
""", """
async def retry_backoff(op, retries, base, sleep):
    for i in range(retries):
        try:
            return op()
        except Exception:
            sleep(base)
""", """
async def retry_backoff(op, retries, base, sleep):
    for attempt in range(retries + 1):
        try:
            return await op()
        except OSError:
            if attempt == retries:
                raise
            await sleep(base * 2 ** attempt)
""", [
    (_ns(_FLAKY, "(asyncio.run(retry_backoff(flaky(2), 3, 1, sleep)), waits)"), "('done', [1, 2])"),
    (_ns(_FLAKY, "(asyncio.run(retry_backoff(flaky(0), 3, 1, sleep)), waits)"), "('done', [])"),
    (_ns(_FLAKY, "(__import__('unittest').TestCase().assertRaises(OSError, asyncio.run, retry_backoff(flaky(9), 3, 5, sleep)), waits, len(calls))"),
     "(None, [5, 10, 20], 4)"),
    (_ns(_FLAKY, "(__import__('unittest').TestCase().assertRaises(KeyError, asyncio.run, retry_backoff(flaky(9, KeyError), 3, 1, sleep)), len(calls))"),
     "(None, 1)"),
    (_ns(_FLAKY, "(asyncio.run(retry_backoff(flaky(1), 1, 0.5, sleep)), waits)"), "('done', [0.5])"),
])

_lab("059", T, "asyncio: fix a deadlocked worker pipeline", "drain_queue", """
Implement drain_queue(items, handle, workers) correctly: the worker pipeline currently never finishes.
Put the items on an asyncio.Queue, process them with workers concurrent workers that await handle(item), and return the
list of results in the order of items. Every worker task must be finished or cancelled before returning. If handle
raises for an item, store the string 'failed' for it and keep going.
""", """
import asyncio


async def drain_queue(items, handle, workers):
    queue = asyncio.Queue()
    for item in items:
        queue.put_nowait(item)
    results = []

    async def worker():
        while True:
            item = await queue.get()
            results.append(await handle(item))

    await asyncio.gather(*(worker() for _ in range(workers)))
    return results
""", """
import asyncio


async def drain_queue(items, handle, workers):
    queue = asyncio.Queue()
    for pair in enumerate(items):
        queue.put_nowait(pair)
    results = [None] * queue.qsize()

    async def worker():
        while not queue.empty():
            i, item = queue.get_nowait()
            try:
                results[i] = await handle(item)
            except Exception:
                results[i] = 'failed'

    await asyncio.gather(*(worker() for _ in range(workers)))
    return results
""", [
    (_ns(_JOBS, "run(asyncio.wait_for(drain_queue([1, 2, 3], job, 2), 2))"), "[1, 2, 3]"),
    (_ns(_JOBS, "run(asyncio.wait_for(drain_queue([], job, 3), 2))"), "[]"),
    (_ns(_JOBS, "run(asyncio.wait_for(drain_queue([5, 1, 2], lambda i: job(i, i / 100), 3), 2))"), "[5, 1, 2]"),
    (_ns(_JOBS, "run(asyncio.wait_for(drain_queue([1, 0, 2], lambda i: job(i) if i else boom('z'), 1), 2))"), "[1, 'failed', 2]"),
    (_ns(_JOBS, "(run(asyncio.wait_for(drain_queue(list(range(8)), job, 3), 2)), active[1])[1]"), "3"),
    (_ns(_JOBS + "async def main():\n    await drain_queue([1], job, 4)\n    await asyncio.sleep(0)\n    return len(asyncio.all_tasks())\n",
         "run(asyncio.wait_for(main(), 2))"), "1"),
])

_lab("069", T, "asyncio: fix mirror failover", "first_success", """
Implement first_success(attempts) correctly: it should return the first mirror that succeeds, not merely the first to finish.
attempts is a list of awaitables, run concurrently. Return the result of the first one that completes without an
exception, after cancelling the ones still running and waiting for them to stop. If all fail (or the list is empty),
raise RuntimeError.
""", """
import asyncio


async def first_success(attempts):
    done, pending = await asyncio.wait([asyncio.ensure_future(a) for a in attempts],
                                       return_when=asyncio.FIRST_COMPLETED)
    return done.pop().result()
""", """
import asyncio


async def first_success(attempts):
    pending = {asyncio.ensure_future(a) for a in attempts}
    try:
        while pending:
            done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            winners = [t for t in done if t.exception() is None]
            if winners:
                return winners[0].result()
        raise RuntimeError('all attempts failed')
    finally:
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.wait(pending)
""", [
    (_ns(_JOBS, "run(first_success([boom('a'), job('b', 0.02), job('c', 5)]))"), "'b'"),
    (_ns(_JOBS, "(run(first_success([job('slow', 5), job('fast')])), log)"), "('fast', [('cancelled', 'slow')])"),
    (_ns(_JOBS, "__import__('unittest').TestCase().assertRaises(RuntimeError, run, first_success([boom('a'), boom('b', 0.01)]))"), "None"),
    (_ns(_JOBS, "__import__('unittest').TestCase().assertRaises(RuntimeError, run, first_success([]))"), "None"),
    (_ns(_JOBS, "run(first_success([boom('a'), boom('b'), job(0, 0.02)]))"), "0"),
])

_lab("079", T, "asyncio: fix the lost-update race", "ByteCounter", """
Implement ByteCounter(store) correctly: concurrent add() calls currently overwrite each other's totals.
store has async methods read() -> int and write(total). await add(n) must read the total, add n and write it back, and
must return the new total, so that no update is lost when many add() calls run concurrently on one counter. A failed
write must not block later calls. Separate counters must not block each other.
""", """
class ByteCounter:
    def __init__(self, store):
        self.store = store

    async def add(self, n):
        total = await self.store.read()
        await self.store.write(total + n)
        return total + n
""", """
import asyncio


class ByteCounter:
    def __init__(self, store):
        self.store = store
        self.lock = asyncio.Lock()

    async def add(self, n):
        async with self.lock:
            total = await self.store.read() + n
            await self.store.write(total)
            return total
""", [
    (_ns("""
import asyncio
class Store:
    total = 0
    fail = False
    async def read(self):
        await asyncio.sleep(0)
        return self.total
    async def write(self, v):
        await asyncio.sleep(0)
        if self.fail:
            self.fail = False
            raise OSError
        self.total = v
async def main():
    s = Store()
    c = ByteCounter(s)
    await asyncio.gather(*(c.add(1) for _ in range(20)))
    return s.total
""", "asyncio.run(main())"), "20"),
    (_ns("""
import asyncio
class Store:
    total = 5
    async def read(self):
        await asyncio.sleep(0)
        return self.total
    async def write(self, v):
        await asyncio.sleep(0)
        self.total = v
async def main():
    c = ByteCounter(Store())
    return sorted(await asyncio.gather(c.add(10), c.add(100)))
""", "asyncio.run(main())"), "[15, 115]"),
    (_ns("""
import asyncio
class Store:
    total = 0
    fail = True
    async def read(self):
        return self.total
    async def write(self, v):
        if self.fail:
            self.fail = False
            raise OSError
        self.total = v
async def main():
    c = ByteCounter(Store())
    first = await asyncio.gather(c.add(1), return_exceptions=True)
    return type(first[0]).__name__, await asyncio.wait_for(c.add(2), 1)
""", "asyncio.run(main())"), "('OSError', 2)"),
    (_ns("""
import asyncio
class Store:
    def __init__(self, gate=None):
        self.total, self.gate = 0, gate
    async def read(self):
        if self.gate:
            await self.gate.wait()
        return self.total
    async def write(self, v):
        self.total = v
async def main():
    stuck = asyncio.ensure_future(ByteCounter(Store(asyncio.Event())).add(1))
    await asyncio.sleep(0)
    got = await asyncio.wait_for(ByteCounter(Store()).add(3), 1)
    stuck.cancel()
    return got
""", "asyncio.run(main())"), "3"),
    (_ns("""
import asyncio
class Store:
    total = 0
    writes = []
    async def read(self):
        await asyncio.sleep(0.001)
        return self.total
    async def write(self, v):
        self.writes.append(v)
        await asyncio.sleep(0.001)
        self.total = v
async def main():
    c = ByteCounter(Store())
    await asyncio.gather(c.add(1), c.add(2), c.add(3))
    return c.store.writes
""", "asyncio.run(main())"), "[1, 3, 6]"),
])

# --- HTTP APIs ---------------------------------------------------------------
T = "operate-http-api"

_lab("013", T, "HTTP: build a URL with query parameters", "build_url", """
Implement build_url(base, params) that adds query parameters to a URL.
Keep any query already present in base and append the new parameters after it, in the order of the params dict.
Skip values that are None. A list or tuple value repeats the key once per item. Booleans are written 'true' or 'false'.
Encode with standard form encoding (space becomes '+'). A fragment ('#...') stays at the end.
""", """
def build_url(base, params):
    pass
""", """
from urllib.parse import urlencode, urlsplit, urlunsplit


def build_url(base, params):
    parts = urlsplit(base)
    pairs = []
    for key, value in params.items():
        for item in value if isinstance(value, (list, tuple)) else [value]:
            if item is not None:
                pairs.append((key, str(item).lower() if isinstance(item, bool) else item))
    query = '&'.join(q for q in (parts.query, urlencode(pairs)) if q)
    return urlunsplit(parts._replace(query=query))
""", [
    ("build_url('https://api.test/items', {'q': 'a b', 'page': 2})", "'https://api.test/items?q=a+b&page=2'"),
    ("build_url('/s?x=1#top', {'y': '&='})", "'/s?x=1&y=%26%3D#top'"),
    ("build_url('/s', {'tag': ['a', 'b'], 'none': None})", "'/s?tag=a&tag=b'"),
    ("build_url('/s', {'live': True, 'dry': False, 'n': 0})", "'/s?live=true&dry=false&n=0'"),
    ("build_url('/s', {})", "'/s'"),
])

_lab("023", T, "HTTP: negotiate the response content type", "negotiate", """
Implement negotiate(accept, offered) that picks the response type from an Accept header.
accept is a header such as 'text/html, application/json;q=0.9, */*;q=0.1'; offered is the server's list of types in
order of preference. The quality of an offered type is the q value (default 1) of the most specific matching entry:
exact type, then 'type/*', then '*/*'. Return the offered type with the highest quality above 0; ties go to the earlier
one in offered. An empty header accepts anything. Return None when nothing is acceptable.
""", """
def negotiate(accept, offered):
    pass
""", """
def negotiate(accept, offered):
    ranges = {}
    for item in (accept or '*/*').split(','):
        name, *params = [p.strip() for p in item.split(';')]
        q = 1.0
        for p in params:
            if p.startswith('q='):
                q = float(p[2:])
        ranges[name.lower()] = q
    best, best_q = None, 0
    for offer in offered:
        for key in (offer.lower(), offer.split('/')[0].lower() + '/*', '*/*'):
            if key in ranges:
                if ranges[key] > best_q:
                    best, best_q = offer, ranges[key]
                break
    return best
""", [
    ("negotiate('text/html, application/json;q=0.9', ['application/json', 'text/html'])", "'text/html'"),
    ("negotiate('', ['application/json', 'text/csv'])", "'application/json'"),
    ("negotiate('image/png', ['application/json'])", "None"),
    ("negotiate('text/*;q=0.5, text/csv;q=0, */*;q=0.1', ['text/csv', 'text/plain'])", "'text/plain'"),
    ("negotiate('*/*;q=0.8, application/xml', ['application/json', 'application/xml'])", "'application/xml'"),
    ("negotiate('application/json;q=0', ['application/json'])", "None"),
])

_lab("033", T, "HTTP: route requests with path parameters", "match_route", """
Implement match_route(routes, method, path) that finds the handler for a request.
routes is a list of (method, pattern, handler_name). A pattern segment in braces, such as '/users/{id}', matches one
non-empty segment. Ignore a trailing slash (except the root '/') and any query string. When several patterns match,
prefer the one with more literal segments, then the earlier one. Return (200, handler_name, params). If the path matches
only under other methods return (405, None, {}); if it matches nothing return (404, None, {}).
""", """
def match_route(routes, method, path):
    pass
""", """
def match_route(routes, method, path):
    parts = path.split('?')[0].strip('/').split('/')
    best, seen_path = None, False
    for route_method, pattern, handler in routes:
        segments = pattern.strip('/').split('/')
        if len(segments) != len(parts):
            continue
        params, literals = {}, 0
        for seg, part in zip(segments, parts):
            if seg.startswith('{') and part:
                params[seg[1:-1]] = part
            elif seg == part:
                literals += 1
            else:
                break
        else:
            seen_path = True
            if route_method == method and (best is None or literals > best[0]):
                best = (literals, handler, params)
    if best:
        return 200, best[1], best[2]
    return (405 if seen_path else 404), None, {}
""", [
    ("match_route([('GET', '/users/{id}', 'get_user')], 'GET', '/users/7?full=1')", "(200, 'get_user', {'id': '7'})"),
    ("match_route([('GET', '/users/{id}', 'one'), ('GET', '/users/me', 'me')], 'GET', '/users/me/')", "(200, 'me', {})"),
    ("match_route([('GET', '/users/{id}', 'one')], 'DELETE', '/users/7')", "(405, None, {})"),
    ("match_route([('GET', '/users/{id}', 'one')], 'GET', '/users//')", "(404, None, {})"),
    ("match_route([('GET', '/', 'home')], 'GET', '/')", "(200, 'home', {})"),
    ("match_route([('GET', '/o/{org}/r/{repo}', 'repo')], 'GET', '/o/acme/r/api')", "(200, 'repo', {'org': 'acme', 'repo': 'api'})"),
])

_lab("043", T, "HTTP: paginate a collection", "paginate", """
Implement paginate(items, page, per_page, path) that returns one page of a list endpoint.
page and per_page are the raw query strings or None; the defaults are 1 and 20, and per_page above 100 becomes 100.
A value that is not a whole number of at least 1 gives {'status': 400}. Otherwise return {'status': 200, 'data': [...],
'total': n, 'pages': p, 'next': url_or_None, 'prev': url_or_None}. pages is at least 1. URLs are
'path?page=N&per_page=M' with the effective values. A page past the end has empty data, next None and prev pointing at
the last page.
""", """
def paginate(items, page, per_page, path):
    pass
""", """
def paginate(items, page, per_page, path):
    values = []
    for raw, default in ((page, 1), (per_page, 20)):
        if raw is None:
            values.append(default)
        elif raw.isdigit() and int(raw) >= 1:
            values.append(int(raw))
        else:
            return {'status': 400}
    number, size = values[0], min(values[1], 100)
    pages = max(1, -(-len(items) // size))

    def url(n):
        return f'{path}?page={n}&per_page={size}'

    return {'status': 200, 'data': items[(number - 1) * size:number * size], 'total': len(items), 'pages': pages,
            'next': url(number + 1) if number < pages else None,
            'prev': url(min(number - 1, pages)) if number > 1 else None}
""", [
    ("paginate([1, 2, 3, 4, 5], '2', '2', '/i')",
     "{'status': 200, 'data': [3, 4], 'total': 5, 'pages': 3, 'next': '/i?page=3&per_page=2', 'prev': '/i?page=1&per_page=2'}"),
    ("paginate([], None, None, '/i')", "{'status': 200, 'data': [], 'total': 0, 'pages': 1, 'next': None, 'prev': None}"),
    ("paginate([1, 2, 3], '9', '2', '/i')",
     "{'status': 200, 'data': [], 'total': 3, 'pages': 2, 'next': None, 'prev': '/i?page=2&per_page=2'}"),
    ("len(paginate(list(range(300)), None, '500', '/i')['data'])", "100"),
    ("paginate([1], '0', None, '/i')", "{'status': 400}"),
    ("paginate([1], None, '-1', '/i')", "{'status': 400}"),
    ("paginate([1], 'two', None, '/i')", "{'status': 400}"),
])

_lab("053", T, "HTTP client: decide whether to retry", "retry_delay", """
Implement retry_delay(method, status, attempt, headers) that tells an API client how long to wait before retrying.
Return None for no retry, otherwise seconds. Retry only statuses 429, 502, 503 and 504, only while attempt (1 for the
first failure) is below 5, and only for GET, HEAD, PUT, DELETE or OPTIONS, or any method when headers contains
'Idempotency-Key'. Header names are case-insensitive. If Retry-After is a whole number of seconds, use it (at most 60);
otherwise wait 2 ** (attempt - 1) seconds.
""", """
def retry_delay(method, status, attempt, headers):
    pass
""", """
def retry_delay(method, status, attempt, headers):
    low = {k.lower(): v for k, v in headers.items()}
    if status not in (429, 502, 503, 504) or attempt >= 5:
        return None
    if method.upper() not in ('GET', 'HEAD', 'PUT', 'DELETE', 'OPTIONS') and 'idempotency-key' not in low:
        return None
    after = low.get('retry-after', '').strip()
    if after.isdigit():
        return min(int(after), 60)
    return 2 ** (attempt - 1)
""", [
    ("retry_delay('GET', 503, 3, {})", "4"),
    ("retry_delay('POST', 503, 1, {})", "None"),
    ("retry_delay('POST', 429, 1, {'idempotency-key': 'k', 'RETRY-AFTER': '7'})", "7"),
    ("retry_delay('get', 429, 2, {'Retry-After': '3600'})", "60"),
    ("retry_delay('GET', 502, 4, {'Retry-After': 'Wed, 21 Oct 2026 07:28:00 GMT'})", "8"),
    ("(retry_delay('GET', 500, 1, {}), retry_delay('GET', 503, 5, {}))", "(None, None)"),
    ("retry_delay('GET', 504, 1, {'Retry-After': '0'})", "0"),
])

_lab("063", T, "HTTP caching: interpret Cache-Control", "cache_policy", """
Implement cache_policy(header, shared) that decides how long a response may be cached.
header is a Cache-Control value such as 'public, max-age=60, s-maxage=600'; shared says whether the cache is shared
(a CDN) or private (a browser). Directive names are case-insensitive. Return 0 for 'no-store' or 'no-cache', and for
'private' in a shared cache. Otherwise a shared cache uses s-maxage when present, else max-age; a private cache uses
max-age. Return the number of seconds as an int, or None when no usable lifetime is given. A lifetime that is not a
whole number is ignored.
""", """
def cache_policy(header, shared):
    pass
""", """
def cache_policy(header, shared):
    directives = {}
    for item in header.split(','):
        name, _, value = item.strip().partition('=')
        directives[name.strip().lower()] = value.strip().strip('"')
    if 'no-store' in directives or 'no-cache' in directives or (shared and 'private' in directives):
        return 0
    for name in (('s-maxage', 'max-age') if shared else ('max-age',)):
        if directives.get(name, '').isdigit():
            return int(directives[name])
    return None
""", [
    ("cache_policy('public, max-age=60, s-maxage=600', True)", "600"),
    ("cache_policy('public, max-age=60, s-maxage=600', False)", "60"),
    ("(cache_policy('private, max-age=30', True), cache_policy('private, max-age=30', False))", "(0, 30)"),
    ("cache_policy('Max-Age=100, No-Store', False)", "0"),
    ("cache_policy('', True)", "None"),
    ("cache_policy('max-age=abc, must-revalidate', False)", "None"),
    ("cache_policy('s-maxage=5', False)", "None"),
])

_lab("073", T, "HTTP: rate limit with a token bucket", "TokenBucket", """
Implement TokenBucket(capacity, rate) with a method take(now) that rate limits requests to an API.
The bucket starts full. rate tokens are added per second, continuously, up to capacity. take(now) receives the current
time in seconds (never decreasing). If at least one token is available it consumes one and returns (True, 0); otherwise
it returns (False, wait) where wait is the number of whole seconds, rounded up, until a token is available.
""", """
class TokenBucket:
    def __init__(self, capacity, rate):
        pass

    def take(self, now):
        pass
""", """
import math


class TokenBucket:
    def __init__(self, capacity, rate):
        self.capacity, self.rate = capacity, rate
        self.tokens = capacity
        self.last = None

    def take(self, now):
        if self.last is not None:
            self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.rate)
        self.last = now
        if self.tokens >= 1:
            self.tokens -= 1
            return True, 0
        return False, math.ceil((1 - self.tokens) / self.rate - 1e-9)
""", [
    ("(lambda b: [b.take(0), b.take(0), b.take(0)])(TokenBucket(2, 1))", "[(True, 0), (True, 0), (False, 1)]"),
    ("(lambda b: [b.take(100), b.take(100), b.take(102), b.take(102)])(TokenBucket(1, 0.5))",
     "[(True, 0), (False, 2), (True, 0), (False, 2)]"),
    ("(lambda b: [b.take(0), b.take(1), b.take(2)])(TokenBucket(1, 0.5))", "[(True, 0), (False, 1), (True, 0)]"),
    ("(lambda b: [b.take(0)] + [b.take(1000)[0] for _ in range(4)])(TokenBucket(3, 1))", "[(True, 0), True, True, True, False]"),
    ("(lambda b: [b.take(t)[0] for t in (0, 0.5, 1.0)])(TokenBucket(1, 2))", "[True, True, True]"),
])

_lab("083", T, "HTTP: validate a JSON request body", "parse_order_request", """
Implement parse_order_request(content_type, body) that validates the body of a POST /orders request.
Return (status, payload). 415 when the media type (ignoring parameters and case) is not application/json. 400 when the
body is not valid JSON or not an object. 422 when fields are wrong, with payload {'fields': sorted list of bad names}:
'sku' must be a non-empty string, 'quantity' an integer from 1 to 100 (not a boolean), 'note' is optional and must be a
string, and no other fields are allowed. Errors 415 and 400 have payload None. On success return (201, the parsed object).
""", """
def parse_order_request(content_type, body):
    pass
""", """
import json


def parse_order_request(content_type, body):
    if content_type.split(';')[0].strip().lower() != 'application/json':
        return 415, None
    try:
        data = json.loads(body)
    except ValueError:
        return 400, None
    if not isinstance(data, dict):
        return 400, None
    bad = [k for k in data if k not in ('sku', 'quantity', 'note')]
    if not isinstance(data.get('sku'), str) or not data.get('sku'):
        bad.append('sku')
    quantity = data.get('quantity')
    if type(quantity) is not int or not 1 <= quantity <= 100:
        bad.append('quantity')
    if 'note' in data and not isinstance(data['note'], str):
        bad.append('note')
    if bad:
        return 422, {'fields': sorted(bad)}
    return 201, data
""", [
    ("parse_order_request('application/json', '{\"sku\": \"A\", \"quantity\": 2}')", "(201, {'sku': 'A', 'quantity': 2})"),
    ("parse_order_request('Application/JSON; charset=utf-8', '{\"sku\": \"A\", \"quantity\": 100, \"note\": \"\"}')[0]", "201"),
    ("parse_order_request('text/plain', '{}')", "(415, None)"),
    ("parse_order_request('application/json', '{bad')", "(400, None)"),
    ("parse_order_request('application/json', '[1]')", "(400, None)"),
    ("parse_order_request('application/json', '{\"quantity\": true, \"note\": 1, \"price\": 0}')",
     "(422, {'fields': ['note', 'price', 'quantity', 'sku']})"),
    ("parse_order_request('application/json', '{\"sku\": \"\", \"quantity\": 101}')", "(422, {'fields': ['quantity', 'sku']})"),
])

# --- Packaging and observability ---------------------------------------------
T = "observability-packaging"

_lab("018", T, "Releases: order semantic versions", "sort_versions", """
Implement sort_versions(versions) that sorts semantic version strings from oldest to newest.
Each is 'MAJOR.MINOR.PATCH', optionally followed by '-' and a pre-release such as 'rc.1', and optionally '+build'.
Compare the three numbers numerically. A pre-release is older than the same version without one. Pre-release parts are
split at '.' and compared left to right: numeric parts numerically, text parts alphabetically, numeric before text, and
a shorter list is older when all shared parts are equal. Build metadata is ignored (keep the input order for ties).
Return the original strings in a new list.
""", """
def sort_versions(versions):
    pass
""", """
def sort_versions(versions):
    def key(version):
        core, _, pre = version.split('+')[0].partition('-')
        parts = [(0, int(p), '') if p.isdigit() else (1, 0, p) for p in pre.split('.')] if pre else []
        return [int(n) for n in core.split('.')], not pre, parts

    return sorted(versions, key=key)
""", [
    ("sort_versions(['1.10.0', '1.9.0', '1.10.0-rc.1'])", "['1.9.0', '1.10.0-rc.1', '1.10.0']"),
    ("sort_versions([])", "[]"),
    ("sort_versions(['1.0.0-rc.11', '1.0.0-rc.2', '1.0.0-beta', '1.0.0-alpha.1', '1.0.0-alpha'])",
     "['1.0.0-alpha', '1.0.0-alpha.1', '1.0.0-beta', '1.0.0-rc.2', '1.0.0-rc.11']"),
    ("sort_versions(['1.0.0-alpha.x', '1.0.0-alpha.7'])", "['1.0.0-alpha.7', '1.0.0-alpha.x']"),
    ("sort_versions(['2.0.0+b', '2.0.0+a', '10.0.0', '2.0.1-rc.1+x'])", "['2.0.0+b', '2.0.0+a', '2.0.1-rc.1+x', '10.0.0']"),
])

_lab("028", T, "Packaging: check a version against a specifier", "satisfies", """
Implement satisfies(version, spec) that checks whether a release matches a dependency specifier.
version is dotted numbers such as '2.4' or '2.4.1'. spec is a comma-separated list of clauses using ==, !=, >=, <=, >
or <, for example '>=1.2,<2'; all clauses must hold and an empty spec matches anything. Missing parts count as 0, so
'2' equals '2.0.0'. '==' and '!=' also accept a trailing '.*', which compares only the parts written before it.
An unknown operator raises ValueError.
""", """
def satisfies(version, spec):
    pass
""", """
import operator
import re

OPS = {'==': operator.eq, '!=': operator.ne, '>=': operator.ge, '<=': operator.le, '>': operator.gt, '<': operator.lt}


def satisfies(version, spec):
    have = [int(p) for p in version.split('.')]
    for clause in filter(None, (c.strip() for c in spec.split(','))):
        m = re.fullmatch(r'(==|!=|>=|<=|>|<)\\s*(\\d+(?:\\.\\d+)*)(\\.\\*)?', clause)
        if not m or (m.group(3) and m.group(1) not in ('==', '!=')):
            raise ValueError(clause)
        want = [int(p) for p in m.group(2).split('.')]
        width = len(want) if m.group(3) else max(len(have), len(want))
        a = (have + [0] * width)[:width]
        b = (want + [0] * width)[:width]
        if not OPS[m.group(1)](a, b):
            return False
    return True
""", [
    ("satisfies('1.4.2', '>=1.2,<2')", "True"),
    ("(satisfies('2', '<2.0.0'), satisfies('2', '==2.0.0'))", "(False, True)"),
    ("(satisfies('1.10', '>1.9'), satisfies('1.10', '<=1.9'))", "(True, False)"),
    ("(satisfies('3.1.7', '==3.1.*'), satisfies('3.10', '==3.1.*'), satisfies('3.1.2', '!=3.1.*'))", "(True, False, False)"),
    ("satisfies('5.0', '')", "True"),
    ("satisfies('1.5', '>=1, !=1.5.0')", "False"),
    (_raises("ValueError", "satisfies, '1.0', '~=1.0'"), "None"),
])

_lab("038", T, "Metrics: render an exposition-format histogram", "histogram_lines", """
Implement histogram_lines(name, samples, buckets) that renders observations as a Prometheus histogram.
buckets is a list of upper bounds in increasing order. Return a list of text lines: one
name_bucket{le="B"} C line per bound, where C counts samples <= B (cumulative), then name_bucket{le="+Inf"} with the
total count, then 'name_sum S' and 'name_count N'. Write bounds and the sum with repr of float(x), for example '1.0'.
""", """
def histogram_lines(name, samples, buckets):
    pass
""", """
def histogram_lines(name, samples, buckets):
    lines = [f'{name}_bucket{{le="{float(b)!r}"}} {sum(s <= b for s in samples)}' for b in buckets]
    lines.append(f'{name}_bucket{{le="+Inf"}} {len(samples)}')
    lines.append(f'{name}_sum {float(sum(samples))!r}')
    lines.append(f'{name}_count {len(samples)}')
    return lines
""", [
    ("histogram_lines('rt', [0.5, 2], [1])", "['rt_bucket{le=\"1.0\"} 1', 'rt_bucket{le=\"+Inf\"} 2', 'rt_sum 2.5', 'rt_count 2']"),
    ("histogram_lines('h', [], [0.1, 1])", "['h_bucket{le=\"0.1\"} 0', 'h_bucket{le=\"1.0\"} 0', 'h_bucket{le=\"+Inf\"} 0', 'h_sum 0.0', 'h_count 0']"),
    ("histogram_lines('h', [1, 1, 3], [1, 2, 3])[:3]", "['h_bucket{le=\"1.0\"} 2', 'h_bucket{le=\"2.0\"} 2', 'h_bucket{le=\"3.0\"} 3']"),
    ("histogram_lines('h', [9], [1])[0:2]", "['h_bucket{le=\"1.0\"} 0', 'h_bucket{le=\"+Inf\"} 1']"),
    ("histogram_lines('h', [0.25, 0.25], [0.25])[2]", "'h_sum 0.5'"),
])

_lab("048", T, "SLOs: compute the remaining error budget", "error_budget", """
Implement error_budget(total, failed, target) that reports how much of a service's error budget is left.
target is the success objective as a percentage, such as 99.9. The budget is the number of requests allowed to fail:
total * (100 - target) / 100. Return {'availability': percent of successful requests rounded to 3 decimals,
'budget_left': percent of the budget not yet used rounded to 1 decimal (negative when overspent), 'met': bool}.
With no requests availability is 100.0, budget_left 100.0 and met True. A target of 100 means no failures are allowed:
budget_left is 100.0 with no failures and 0.0 otherwise. failed outside 0..total raises ValueError.
""", """
def error_budget(total, failed, target):
    pass
""", """
def error_budget(total, failed, target):
    if not 0 <= failed <= total:
        raise ValueError('failed out of range')
    availability = 100.0 if total == 0 else 100 * (total - failed) / total
    allowed = total * (100 - target) / 100
    if failed == 0:
        left = 100.0
    elif allowed == 0:
        left = 0.0
    else:
        left = 100 * (1 - failed / allowed)
    met = failed <= allowed + 1e-9
    return {'availability': round(availability, 3), 'budget_left': round(left, 1) + 0.0, 'met': met}
""", [
    ("error_budget(10000, 5, 99.9)", "{'availability': 99.95, 'budget_left': 50.0, 'met': True}"),
    ("error_budget(0, 0, 99.0)", "{'availability': 100.0, 'budget_left': 100.0, 'met': True}"),
    ("error_budget(1000, 30, 99.0)", "{'availability': 97.0, 'budget_left': -200.0, 'met': False}"),
    ("error_budget(1000, 1, 99.9)", "{'availability': 99.9, 'budget_left': 0.0, 'met': True}"),
    ("error_budget(3, 1, 100)", "{'availability': 66.667, 'budget_left': 0.0, 'met': False}"),
    (_raises("ValueError", "error_budget, 5, 6, 99"), "None"),
])

_lab("058", T, "Packaging: decode a wheel filename", "parse_wheel", """
Implement parse_wheel(filename) that splits a wheel filename into its parts.
The form is name-version(-build)?-python-abi-platform.whl. Return {'name', 'version', 'build', 'python', 'abi',
'platform'}. name has '_' replaced by '-' and is lower-cased; build is None when absent and otherwise must start with a
digit; python, abi and platform are lists obtained by splitting at '.'. Anything else (wrong extension, wrong number of
parts, empty part, build not starting with a digit) raises ValueError.
""", """
def parse_wheel(filename):
    pass
""", """
def parse_wheel(filename):
    if not filename.endswith('.whl'):
        raise ValueError('not a wheel')
    parts = filename[:-4].split('-')
    if len(parts) not in (5, 6) or not all(parts):
        raise ValueError('bad wheel name')
    build = parts.pop(2) if len(parts) == 6 else None
    if build is not None and not build[0].isdigit():
        raise ValueError('bad build tag')
    name, version, python, abi, platform = parts
    return {'name': name.replace('_', '-').lower(), 'version': version, 'build': build,
            'python': python.split('.'), 'abi': abi.split('.'), 'platform': platform.split('.')}
""", [
    ("parse_wheel('requests-2.31.0-py3-none-any.whl')",
     "{'name': 'requests', 'version': '2.31.0', 'build': None, 'python': ['py3'], 'abi': ['none'], 'platform': ['any']}"),
    ("parse_wheel('My_Pkg-1.0-2b-py2.py3-none-any.whl')",
     "{'name': 'my-pkg', 'version': '1.0', 'build': '2b', 'python': ['py2', 'py3'], 'abi': ['none'], 'platform': ['any']}"),
    ("parse_wheel('n-1-cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64.whl')['platform']",
     "['manylinux_2_17_x86_64', 'manylinux2014_x86_64']"),
    (_raises("ValueError", "parse_wheel, 'pkg-1.0.tar.gz'"), "None"),
    (_raises("ValueError", "parse_wheel, 'pkg-1.0-py3-any.whl'"), "None"),
    (_raises("ValueError", "parse_wheel, 'pkg-1.0-x-py3-none-any.whl'"), "None"),
])

_lab("068", T, "Releases: next version from commit messages", "next_version", """
Implement next_version(current, commits) that picks the next release number from conventional commit messages.
current is 'MAJOR.MINOR.PATCH'. A commit whose first line has '!' just before the ':' or whose body has a line starting
'BREAKING CHANGE:' is breaking; otherwise 'feat' is a feature and 'fix' or 'perf' is a patch (a scope such as
'feat(api):' is allowed). Apply only the largest bump once: breaking raises major, or minor while major is 0; a feature
raises minor; a patch raises patch; lower parts reset to 0. With no releasable commit return current unchanged.
""", """
def next_version(current, commits):
    pass
""", """
import re


def next_version(current, commits):
    major, minor, patch = (int(p) for p in current.split('.'))
    level = 0
    for message in commits:
        lines = message.split('\\n')
        m = re.match(r'(\\w+)(\\([^)]*\\))?(!)?:', lines[0])
        if (m and m.group(3)) or any(line.startswith('BREAKING CHANGE:') for line in lines[1:]):
            level = 3
        elif m and m.group(1) == 'feat':
            level = max(level, 2)
        elif m and m.group(1) in ('fix', 'perf'):
            level = max(level, 1)
    if level == 3 and major:
        return f'{major + 1}.0.0'
    if level >= 2:
        return f'{major}.{minor + 1}.0'
    if level == 1:
        return f'{major}.{minor}.{patch + 1}'
    return current
""", [
    ("next_version('1.2.3', ['fix: a', 'feat(api): b', 'feat: c'])", "'1.3.0'"),
    ("next_version('1.2.3', ['docs: x', 'chore: y'])", "'1.2.3'"),
    ("next_version('1.2.3', ['refactor(core)!: drop v1'])", "'2.0.0'"),
    ("next_version('1.2.3', ['fix: a\\n\\nBREAKING CHANGE: config renamed'])", "'2.0.0'"),
    ("next_version('0.4.1', ['feat!: new api'])", "'0.5.0'"),
    ("next_version('2.0.9', ['perf: faster', 'feature flags removed'])", "'2.0.10'"),
])

_lab("078", T, "Tracing: compute self time per span", "self_times", """
Implement self_times(spans) that shows where a request really spends its time.
Each span is a dict {'id', 'parent', 'name', 'start', 'end'} with parent None for roots. A span's self time is its
duration minus the time covered by its direct children; children may overlap each other (parallel calls) and may stick
out of the parent, so count only the union of their intervals clipped to the parent. Return a list of (name, total self
time) summed per name, sorted by time descending and then by name.
""", """
def self_times(spans):
    pass
""", """
def self_times(spans):
    children = {}
    for s in spans:
        children.setdefault(s['parent'], []).append(s)
    totals = {}
    for s in spans:
        covered, edge = 0, s['start']
        for c in sorted(children.get(s['id'], []), key=lambda c: c['start']):
            lo, hi = max(c['start'], edge), min(c['end'], s['end'])
            if hi > lo:
                covered += hi - lo
                edge = hi
        totals[s['name']] = totals.get(s['name'], 0) + s['end'] - s['start'] - covered
    return sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))
""", [
    ("self_times([{'id': 1, 'parent': None, 'name': 'GET', 'start': 0, 'end': 100}, {'id': 2, 'parent': 1, 'name': 'db', 'start': 10, 'end': 40}])",
     "[('GET', 70), ('db', 30)]"),
    ("self_times([])", "[]"),
    ("self_times([{'id': 1, 'parent': None, 'name': 'r', 'start': 0, 'end': 10}, {'id': 2, 'parent': 1, 'name': 'c', 'start': 1, 'end': 6}, {'id': 3, 'parent': 1, 'name': 'c', 'start': 4, 'end': 8}])",
     "[('c', 9), ('r', 3)]"),
    ("self_times([{'id': 2, 'parent': 1, 'name': 'late', 'start': 5, 'end': 20}, {'id': 1, 'parent': None, 'name': 'r', 'start': 0, 'end': 10}])",
     "[('late', 15), ('r', 5)]"),
    ("self_times([{'id': 1, 'parent': None, 'name': 'a', 'start': 0, 'end': 10}, {'id': 2, 'parent': 1, 'name': 'b', 'start': 0, 'end': 10}, {'id': 3, 'parent': 2, 'name': 'c', 'start': 2, 'end': 4}, {'id': 4, 'parent': 1, 'name': 'd', 'start': 3, 'end': 5}])",
     "[('b', 8), ('c', 2), ('d', 2), ('a', 0)]"),
])

# --- Files -------------------------------------------------------------------
T = "build-files"

_lab("012", T, "Files: apply ignore patterns to a file list", "filter_ignored", """
Implement filter_ignored(paths, patterns) that returns the paths a backup should keep.
paths are relative file paths with '/'. Patterns are applied in order and the last one that matches wins; a pattern
starting with '!' keeps the file again. A pattern ending in '/' matches files inside a directory of that name at any
depth. A pattern containing no other '/' is matched against the file name with fnmatch rules (case-sensitive); any
other pattern is matched against the whole path with fnmatch rules. Blank patterns and ones starting '#' are skipped.
""", """
def filter_ignored(paths, patterns):
    pass
""", """
from fnmatch import fnmatchcase


def filter_ignored(paths, patterns):
    keep = []
    for path in paths:
        parts = path.split('/')
        ignored = False
        for pattern in patterns:
            if not pattern or pattern.startswith('#'):
                continue
            negate = pattern.startswith('!')
            body = pattern[1:] if negate else pattern
            if body.endswith('/'):
                hit = body[:-1] in parts[:-1]
            elif '/' in body:
                hit = fnmatchcase(path, body)
            else:
                hit = fnmatchcase(parts[-1], body)
            if hit:
                ignored = not negate
        if not ignored:
            keep.append(path)
    return keep
""", [
    ("filter_ignored(['a.py', 'logs/x.log', 'keep.log'], ['*.log', '!keep.log'])", "['a.py', 'keep.log']"),
    ("filter_ignored(['node_modules/a.js', 'web/node_modules/b.js', 'node_modules'], ['node_modules/'])", "['node_modules']"),
    ("filter_ignored(['docs/a.md', 'src/a.md'], ['docs/*.md'])", "['src/a.md']"),
    ("filter_ignored(['keep.log'], ['!keep.log', '*.log'])", "[]"),
    ("filter_ignored(['A.TMP', 'b.tmp', '#x'], ['', '#x', '*.tmp'])", "['A.TMP', '#x']"),
])

_lab("022", T, "Files: split compound archive extensions", "split_archive_name", """
Implement split_archive_name(path) that separates a file name from its extension, treating tar archives as one unit.
Look only at the last path component. Return (stem, extension). '.tar.gz', '.tar.bz2' and '.tar.xz' are single
extensions; otherwise the extension is the last '.' and what follows. A leading dot (hidden file) does not start an
extension, and a name without an extension returns ''. Matching of the tar forms ignores case, but the returned text
keeps its original case.
""", """
def split_archive_name(path):
    pass
""", """
def split_archive_name(path):
    name = path.rsplit('/', 1)[-1]
    low = name.lower()
    for ext in ('.tar.gz', '.tar.bz2', '.tar.xz'):
        if low.endswith(ext) and len(name) > len(ext):
            return name[:-len(ext)], name[-len(ext):]
    dot = name.rfind('.')
    if dot <= 0:
        return name, ''
    return name[:dot], name[dot:]
""", [
    ("split_archive_name('/b/db-2026.tar.gz')", "('db-2026', '.tar.gz')"),
    ("split_archive_name('report.v2.pdf')", "('report.v2', '.pdf')"),
    ("split_archive_name('/etc/.bashrc')", "('.bashrc', '')"),
    ("split_archive_name('a.d/README')", "('README', '')"),
    ("split_archive_name('LOGS.TAR.XZ')", "('LOGS', '.TAR.XZ')"),
    ("split_archive_name('.env.bak')", "('.env', '.bak')"),
])

_lab("032", T, "Files: build a directory tree from paths", "build_tree", """
Implement build_tree(paths) that turns a list of file paths into a nested dictionary.
A directory is a dict of its entries and a file is None. A path ending in '/' is an empty directory. Ignore empty
segments and '.' segments; an empty path adds nothing. Raise ValueError if a name is used both as a file and as a
directory, or if a path contains '..'.
""", """
def build_tree(paths):
    pass
""", """
def build_tree(paths):
    root = {}
    for path in paths:
        parts = [p for p in path.split('/') if p not in ('', '.')]
        if '..' in parts:
            raise ValueError(path)
        if not parts:
            continue
        node = root
        for part in parts[:-1]:
            node = node.setdefault(part, {})
            if node is None:
                raise ValueError(path)
        last = parts[-1]
        if path.endswith('/'):
            if node.setdefault(last, {}) is None:
                raise ValueError(path)
        else:
            if node.get(last) is not None:
                raise ValueError(path)
            node[last] = None
    return root
""", [
    ("build_tree(['src/a.py', 'src/lib/b.py', 'README'])", "{'src': {'a.py': None, 'lib': {'b.py': None}}, 'README': None}"),
    ("build_tree(['var/log/', './x//y', ''])", "{'var': {'log': {}}, 'x': {'y': None}}"),
    ("build_tree([])", "{}"),
    (_raises("ValueError", "build_tree, ['a', 'a/b']"), "None"),
    (_raises("ValueError", "build_tree, ['a/b', 'a']"), "None"),
    (_raises("ValueError", "build_tree, ['a/../b']"), "None"),
])

_lab("042", T, "Files: pick a name that does not overwrite", "free_name", """
Implement free_name(existing, name) that returns a file name not yet in use.
existing is a collection of names. If name is not in it, return name. Otherwise insert ' (N)' before the extension,
using the smallest N >= 1 that is free: 'a.txt' -> 'a (1).txt'. The extension is the last '.' and what follows, except
that a leading dot is part of the name ('.env' -> '.env (1)'). Comparison ignores letter case, because the target may
be a case-insensitive file system.
""", """
def free_name(existing, name):
    pass
""", """
def free_name(existing, name):
    used = {n.lower() for n in existing}
    if name.lower() not in used:
        return name
    dot = name.rfind('.')
    stem, ext = (name[:dot], name[dot:]) if dot > 0 else (name, '')
    n = 1
    while f'{stem} ({n}){ext}'.lower() in used:
        n += 1
    return f'{stem} ({n}){ext}'
""", [
    ("free_name(['a.txt'], 'a.txt')", "'a (1).txt'"),
    ("free_name([], 'a.txt')", "'a.txt'"),
    ("free_name(['a.txt', 'a (1).txt', 'a (3).txt'], 'a.txt')", "'a (2).txt'"),
    ("free_name(['.env'], '.env')", "'.env (1)'"),
    ("free_name(['Report.PDF'], 'report.pdf')", "'report (1).pdf'"),
    ("free_name(['x.tar.gz', 'Makefile'], 'Makefile')", "'Makefile (1)'"),
])

_lab("052", T, "Files: tail a large log from the end", "tail_lines", """
Implement tail_lines(handle, n, block_size=4096) that returns the last n lines of a binary file without reading it all.
handle is a seekable binary file object. Return a list of the last n lines as bytes without their '\\n'. A newline at
the very end of the file does not create an extra empty line; empty lines elsewhere count. n <= 0 or an empty file
gives []. Read backwards in chunks of block_size and stop as soon as enough data has been seen: the total number of
bytes read must not exceed the size of those lines plus two blocks.
""", """
def tail_lines(handle, n, block_size=4096):
    pass
""", """
def tail_lines(handle, n, block_size=4096):
    if n <= 0:
        return []
    handle.seek(0, 2)
    pos = handle.tell()
    data = b''
    while pos > 0 and data.count(b'\\n') <= n:
        step = min(block_size, pos)
        pos -= step
        handle.seek(pos)
        data = handle.read(step) + data
    if data.endswith(b'\\n'):
        data = data[:-1]
    elif not data:
        return []
    return data.split(b'\\n')[-n:]
""", [
    ("tail_lines(__import__('io').BytesIO(b'a\\nb\\nc\\n'), 2)", "[b'b', b'c']"),
    ("tail_lines(__import__('io').BytesIO(b''), 3)", "[]"),
    ("tail_lines(__import__('io').BytesIO(b'one\\n\\ntwo'), 2, 2)", "[b'', b'two']"),
    ("tail_lines(__import__('io').BytesIO(b'x\\ny'), 9, 1)", "[b'x', b'y']"),
    ("tail_lines(__import__('io').BytesIO(b'\\n'), 1)", "[b'']"),
    ("tail_lines(__import__('io').BytesIO(b'a\\n'), 0)", "[]"),
    (_ns("import io\nclass Counting(io.BytesIO):\n    total = 0\n    def read(self, size=-1):\n        data = super().read(size)\n        self.total += len(data)\n        return data\nf = Counting(b'x' * 100000 + b'\\nlast\\n')",
         "(tail_lines(f, 1, 64), f.total <= 133)"), "([b'last'], True)"),
])

_lab("062", T, "Files: format byte sizes", "human_size", """
Implement human_size(num_bytes) that formats a byte count for a disk report.
Use binary units B, KiB, MiB, GiB, TiB (1 KiB = 1024 B). Below 1024 write whole bytes, such as '512 B'. Otherwise use
the largest unit in which the value is at least 1, with one decimal, such as '1.5 KiB'. If rounding would show 1024.0,
use the next unit instead. TiB is the largest unit. A negative number raises ValueError.
""", """
def human_size(num_bytes):
    pass
""", """
def human_size(num_bytes):
    if num_bytes < 0:
        raise ValueError('negative size')
    if num_bytes < 1024:
        return f'{num_bytes} B'
    value = num_bytes
    for unit in ('KiB', 'MiB', 'GiB', 'TiB'):
        value /= 1024
        if round(value, 1) < 1024 or unit == 'TiB':
            return f'{value:.1f} {unit}'
""", [
    ("human_size(1536)", "'1.5 KiB'"),
    ("(human_size(0), human_size(1023))", "('0 B', '1023 B')"),
    ("human_size(1024)", "'1.0 KiB'"),
    ("human_size(1024 * 1024 - 1)", "'1.0 MiB'"),
    ("human_size(3 * 1024 ** 3)", "'3.0 GiB'"),
    ("human_size(5000 * 1024 ** 4)", "'5000.0 TiB'"),
    (_raises("ValueError", "human_size, -1"), "None"),
])

_lab("072", T, "Backups: compare file manifests by checksum", "manifest_diff", """
Implement manifest_diff(old_manifest, files) that reports what an incremental backup must do.
old_manifest maps a path to the SHA-256 hex digest recorded last time; files maps a path to its current content as
bytes. Return (manifest, added, changed, removed): the new manifest of path to digest, and three sorted lists of paths.
A renamed file counts as one removed and one added. Do not modify old_manifest.
""", """
def manifest_diff(old_manifest, files):
    pass
""", """
import hashlib


def manifest_diff(old_manifest, files):
    new = {path: hashlib.sha256(data).hexdigest() for path, data in files.items()}
    added = sorted(p for p in new if p not in old_manifest)
    changed = sorted(p for p in new if p in old_manifest and old_manifest[p] != new[p])
    removed = sorted(p for p in old_manifest if p not in new)
    return new, added, changed, removed
""", [
    ("manifest_diff({}, {'b': b'2', 'a': b'1'})[1:]", "(['a', 'b'], [], [])"),
    ("manifest_diff({'a': __import__('hashlib').sha256(b'1').hexdigest()}, {'a': b'1'})[1:]", "([], [], [])"),
    ("manifest_diff({'a': 'stale', 'gone': 'x'}, {'a': b'1'})[1:]", "([], ['a'], ['gone'])"),
    ("manifest_diff({}, {'e': b''})[0]", "{'e': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'}"),
    ("(lambda o: (manifest_diff(o, {'n': b'z'})[1:], o))({'m': 'd'})", "((['n'], [], ['m']), {'m': 'd'})"),
])

_lab("082", T, "Files: count lines, words and bytes", "wc_report", """
Implement wc_report(handle) that counts what the 'wc' command counts, without loading the whole file.
handle is a binary file object. Return (lines, words, bytes): lines is the number of newline bytes, words the number of
runs of non-whitespace bytes and bytes the total length. Read with handle.read(size) using a size of at most 65536,
and remember that a word can be split across two reads (handle.read may return fewer bytes than asked).
""", """
def wc_report(handle):
    pass
""", """
def wc_report(handle):
    lines = words = total = 0
    in_word = False
    while True:
        chunk = handle.read(65536)
        if not chunk:
            break
        total += len(chunk)
        lines += chunk.count(b'\\n')
        words += len(chunk.split())
        if in_word and not chunk[:1].isspace():
            words -= 1
        in_word = not chunk[-1:].isspace()
    return lines, words, total
""", [
    ("wc_report(__import__('io').BytesIO(b'one two\\nthree\\n'))", "(2, 3, 14)"),
    ("wc_report(__import__('io').BytesIO(b''))", "(0, 0, 0)"),
    ("wc_report(__import__('io').BytesIO(b'  no newline  '))", "(0, 2, 14)"),
    (_ns("import io\nclass Small(io.BytesIO):\n    def read(self, size=-1):\n        assert 0 < size <= 65536\n        return super().read(min(size, 3))",
         "wc_report(Small(b'alpha beta\\n\\tgamma'))"), "(1, 3, 17)"),
    ("wc_report(__import__('io').BytesIO(b'x' * 70000 + b' y'))", "(0, 2, 70002)"),
])
