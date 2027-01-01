"""Python and data-science topic labs."""
from dev_coding_common import add

# ------------------------------------------------------------------------------------------------ Python

add("python", "py-decorator-retry", "medium", "Write a Retry Decorator for the Inventory Client",
    ticket="Calls from the inventory job to api-prod-01 fail now and then; one failure ends the whole job.",
    task="Write retry(times, on): a decorator that calls the function again while it raises `on`, at most `times` calls in all, then lets the last error out. Keep the wrapped function's name and docstring. Other errors are not retried.",
    starter="""
    def retry(times, on=Exception):
        def decorate(fn):
            return fn
        return decorate
    """,
    solution="""
    import functools

    def retry(times, on=Exception):
        def decorate(fn):
            @functools.wraps(fn)
            def wrapper(*args, **kwargs):
                for attempt in range(1, times + 1):
                    try:
                        return fn(*args, **kwargs)
                    except on:
                        if attempt == times:
                            raise
            return wrapper
        return decorate
    """,
    visible=[("succeeds on the third call", """
    calls = []
    @retry(3, ConnectionError)
    def f():
        calls.append(1)
        if len(calls) < 3:
            raise ConnectionError()
        return 'ok'
    assert f() == 'ok' and len(calls) == 3
    """)],
    hidden=[("gives up after times calls", """
    calls = []
    @retry(2, ConnectionError)
    def f():
        calls.append(1)
        raise ConnectionError('down')
    try:
        f()
    except ConnectionError:
        pass
    else:
        raise AssertionError('the last error must come out')
    assert len(calls) == 2
    """), ("other errors are not retried", """
    calls = []
    @retry(3, ConnectionError)
    def f():
        calls.append(1)
        raise KeyError('x')
    try:
        f()
    except KeyError:
        pass
    assert len(calls) == 1
    """), ("metadata and arguments", """
    @retry(2)
    def stock(sku, n=1):
        'Stock level.'
        return (sku, n)
    assert stock.__name__ == 'stock' and stock.__doc__ == 'Stock level.' and stock('a', n=4) == ('a', 4)
    """)],
    hints=["A decorator with arguments is a function that returns a decorator that returns a wrapper.", "Loop over the attempts inside the wrapper and return on success.",
           "Catch only `on`, and re-raise on the last attempt.", "functools.wraps(fn) keeps the name and docstring."],
    learn=["Decorators with arguments", "functools.wraps"])

add("python", "py-context-manager-lock", "medium", "Always Release the Deployment Lock",
    ticket="A failed deployment left the lock for web-prod-01 held; every later deployment was refused.",
    task="Write the context manager deploy_lock(locks, host): it raises RuntimeError if host is already in the set `locks`, otherwise adds it for the block and removes it afterwards, also when the block raises. The error from the block must still come out.",
    starter="""
    from contextlib import contextmanager

    @contextmanager
    def deploy_lock(locks, host):
        locks.add(host)
        yield host
        locks.remove(host)
    """,
    solution="""
    from contextlib import contextmanager

    @contextmanager
    def deploy_lock(locks, host):
        if host in locks:
            raise RuntimeError(f"{host} is locked")
        locks.add(host)
        try:
            yield host
        finally:
            locks.remove(host)
    """,
    visible=[("released after the block", """
    locks = set()
    with deploy_lock(locks, 'web-prod-01'):
        assert locks == {'web-prod-01'}
    assert locks == set()
    """)],
    hidden=[("released when the block fails", """
    locks = set()
    try:
        with deploy_lock(locks, 'a'):
            raise ValueError('boom')
    except ValueError:
        pass
    else:
        raise AssertionError('the error was swallowed')
    assert locks == set()
    """), ("a held lock is refused and kept", """
    locks = {'a'}
    try:
        with deploy_lock(locks, 'a'):
            raise AssertionError('entered a held lock')
    except RuntimeError:
        pass
    assert locks == {'a'}
    """)],
    hints=["What runs after `yield` when the block raises?", "With contextmanager the exception is raised at the yield.", "Wrap the yield in try/finally. The release then happens even when the block raises.",
           "Check membership before adding, and remove in `finally`."],
    learn=["Context managers", "try/finally around yield"])

add("python", "py-dataclass-host-record", "easy", "Make the Host Record Safe to Share",
    ticket="Two hosts in the inventory report show each other's tags, and a script changed a hostname in passing.",
    task="Make Host a frozen dataclass with name: str, env: str = 'prod' and tags: list that is a new empty list for every instance. Equal fields mean equal hosts.",
    starter="""
    class Host:
        tags = []

        def __init__(self, name, env="prod"):
            self.name = name
            self.env = env
    """,
    solution="""
    from dataclasses import dataclass, field

    @dataclass(frozen=True)
    class Host:
        name: str
        env: str = "prod"
        tags: list = field(default_factory=list)
    """,
    visible=[("equality", "assert Host('a') == Host('a') and Host('a') != Host('b')")],
    hidden=[("tags are not shared", """
    a, b = Host('a'), Host('b')
    a.tags.append('web')
    assert b.tags == []
    """), ("frozen", """
    h = Host('a', env='dev')
    try:
        h.name = 'z'
    except Exception:
        pass
    assert h.name == 'a' and h.env == 'dev'
    """)],
    hints=["A list on the class is one list for all instances.", "dataclasses builds __init__ and __eq__ for you.", "field(default_factory=list) makes a new list each time.",
           "@dataclass(frozen=True) with name, env and tags."],
    learn=["dataclass", "default_factory", "frozen instances"])

add("python", "py-pytest-style-boundary-tests", "medium", "Write Tests That Catch the Discount Bugs",
    ticket="The discount function shipped with an off-by-one twice; the existing test checks one happy value.",
    task="The rule: discount(total) is 0 below 100, 5 from 100 up to 499, and 10 from 500. Write test_discount(discount) with plain asserts so that it passes for a correct function and fails for any version that gets a boundary or a band wrong.",
    starter="""
    def test_discount(discount):
        assert discount(200) == 5
    """,
    solution="""
    def test_discount(discount):
        for total, want in ((0, 0), (99, 0), (100, 5), (499, 5), (500, 10), (10000, 10)):
            assert discount(total) == want, total
    """,
    prelude="""
    def right(t):
        return 10 if t >= 500 else 5 if t >= 100 else 0
    def catches(fn):
        try:
            test_discount(fn)
        except AssertionError:
            return True
        return False
    """,
    visible=[("passes on a correct function", "try:\n    test_discount(right)\nexcept AssertionError:\n    raise AssertionError('your test rejects the correct function')")],
    hidden=[("catches > instead of >= at 100", "test_discount(right)\nassert catches(lambda t: 10 if t >= 500 else 5 if t > 100 else 0)"),
            ("catches > instead of >= at 500", "assert catches(lambda t: 10 if t > 500 else 5 if t >= 100 else 0)"),
            ("catches a boundary one too low", "assert catches(lambda t: 10 if t >= 500 else 5 if t >= 99 else 0)\nassert catches(lambda t: 10 if t >= 499 else 5 if t >= 100 else 0)"),
            ("catches a wrong band", "assert catches(lambda t: 5 if t >= 100 else 0)\nassert catches(lambda t: 10 if t >= 500 else 5)")],
    hints=["Which inputs sit right on a boundary? Try the values just below, at and just above each limit.", "Test the value on each side: 99 and 100, 499 and 500.", "Also one value inside each band. That catches a band which returns the wrong result inside.",
           "Loop over (total, expected) pairs, as parametrize would."],
    learn=["Boundary value tests", "Testing tests with mutants"], limits="pytest itself is not installed; write a plain test function that a pytest file would hold.")

add("python", "py-multiprocessing-chunked-sum", "medium", "Split the Log Count Across Worker Processes",
    ticket="Counting errors in the nightly logs takes an hour on one core.",
    task="Write count_chunk(lines) as a top-level function returning how many lines contain 'ERROR', and count_errors(lines, workers, pool_map) that splits the lines into at most `workers` chunks of nearly equal size and returns the sum of pool_map(count_chunk, chunks). pool_map stands for Pool.map: it refuses lambdas and nested functions, as pickling does.",
    starter="""
    def count_errors(lines, workers, pool_map):
        return sum(pool_map(lambda line: "ERROR" in line, lines))
    """,
    solution="""
    def count_chunk(lines):
        return sum("ERROR" in line for line in lines)

    def count_errors(lines, workers, pool_map):
        size = -(-len(lines) // workers) or 1
        chunks = [lines[i:i + size] for i in range(0, len(lines), size)]
        return sum(pool_map(count_chunk, chunks))
    """,
    prelude="""
    seen = []
    def pool_map(fn, items):
        if fn.__name__ == '<lambda>' or '<locals>' in fn.__qualname__:
            raise TypeError('cannot pickle a local function')
        seen.extend(items)
        return [fn(x) for x in items]
    log = ['ok', 'ERROR a', 'ok', 'ERROR b', 'ok', 'ok', 'ERROR c']
    """,
    visible=[("counts", "assert count_errors(log, 3, pool_map) == 3")],
    hidden=[("work is sent in chunks", "count_errors(log * 10, 4, pool_map)\nassert len(seen) == 4 and sum(len(c) for c in seen) == 70 and max(len(c) for c in seen) <= 18"),
            ("more workers than lines", "assert count_errors(['ERROR'], 8, pool_map) == 1 and count_errors([], 2, pool_map) == 0")],
    hints=["Workers receive the function by name, so it must live at module level.", "One task per line spends more time sending than counting.", "Chunk size is the ceiling of len/workers.",
           "Define count_chunk at top level and map it over slices."],
    learn=["Picklable workers", "Chunking work"], limits="No processes are started: pool_map stands in for multiprocessing.Pool.map, including its pickling rule.")

add("python", "py-pyproject-metadata", "easy", "Fix the Package Metadata So the Build Starts",
    ticket="The internal package opstools will not build on ci-runner-01.",
    task="Make project_problems(data) return a sorted list of what is wrong with a parsed pyproject.toml dict: 'build-system' when build-system.requires or build-backend is missing, 'name' when project.name is missing, 'version' when there is neither project.version nor 'version' in project.dynamic, and 'dependencies' when project.dependencies is not a list of strings (it may be absent).",
    starter="""
    def project_problems(data):
        return [] if "project" in data else ["name"]
    """,
    solution="""
    def project_problems(data):
        out = []
        build, project = data.get("build-system", {}), data.get("project", {})
        if not build.get("requires") or not build.get("build-backend"):
            out.append("build-system")
        if not project.get("name"):
            out.append("name")
        if not project.get("version") and "version" not in project.get("dynamic", []):
            out.append("version")
        deps = project.get("dependencies", [])
        if not isinstance(deps, list) or not all(isinstance(d, str) for d in deps):
            out.append("dependencies")
        return sorted(out)
    """,
    prelude="""
    good = {'build-system': {'requires': ['hatchling'], 'build-backend': 'hatchling.build'}, 'project': {'name': 'opstools', 'version': '1.0', 'dependencies': ['requests>=2']}}
    """,
    visible=[("a good file", "assert project_problems(good) == []")],
    hidden=[("empty file", "assert project_problems({}) == ['build-system', 'name', 'version']"),
            ("dynamic version", "assert project_problems({**good, 'project': {'name': 'x', 'dynamic': ['version']}}) == []"),
            ("poetry style dependencies", "assert project_problems({**good, 'project': {'name': 'x', 'version': '1', 'dependencies': {'requests': '^2'}}}) == ['dependencies']")],
    hints=["pyproject.toml has a build-system table and a project table.", "A version may be declared dynamic. Accept it when the name appears in the dynamic list.", "project.dependencies is a list of requirement strings, not a table.",
           "Check each rule and return sorted(problems)."],
    learn=["pyproject.toml tables"])

add("python", "py-fastapi-route-validation", "medium", "Validate the Order Route Like FastAPI Does",
    ticket="GET /orders/abc returns 500 from the order API; bad input must give 422 and unknown orders 404.",
    task="Write get_order(path_id, query, orders) returning (status, body). path_id must be a positive whole number string and query['limit'] (default '10') a number from 1 to 100, else 422 with body {'detail': [{'loc': ['path', 'order_id']}]} or {'detail': [{'loc': ['query', 'limit']}]} (list every bad field, path first). Unknown id: 404 {'detail': 'Not Found'}. Else 200 with {'id': id, 'lines': the first limit lines}.",
    starter="""
    def get_order(path_id, query, orders):
        order_id = int(path_id)
        return 200, {"id": order_id, "lines": orders[order_id]}
    """,
    solution="""
    def _whole(text):
        return int(text) if str(text).isdigit() else None

    def get_order(path_id, query, orders):
        order_id, limit = _whole(path_id), _whole(query.get("limit", "10"))
        errors = []
        if not order_id:
            errors.append({"loc": ["path", "order_id"]})
        if limit is None or not 1 <= limit <= 100:
            errors.append({"loc": ["query", "limit"]})
        if errors:
            return 422, {"detail": errors}
        if order_id not in orders:
            return 404, {"detail": "Not Found"}
        return 200, {"id": order_id, "lines": orders[order_id][:limit]}
    """,
    prelude="db = {7: list(range(30))}",
    visible=[("a good request", "assert get_order('7', {'limit': '2'}, db) == (200, {'id': 7, 'lines': [0, 1]})")],
    hidden=[("default limit", "assert len(get_order('7', {}, db)[1]['lines']) == 10"),
            ("bad path", "assert get_order('abc', {}, db) == (422, {'detail': [{'loc': ['path', 'order_id']}]})\nassert get_order('0', {}, db)[0] == 422"),
            ("both bad", "assert get_order('-1', {'limit': '500'}, db)[1]['detail'] == [{'loc': ['path', 'order_id']}, {'loc': ['query', 'limit']}]"),
            ("missing order", "assert get_order('9', {}, db) == (404, {'detail': 'Not Found'})")],
    hints=["Validate before converting. A bad value should give a clear error, not an exception.", "FastAPI answers 422 with a list of the fields that failed.", "Collect every error, then decide between 422, 404 and 200.",
           "str.isdigit rejects signs and letters; 0 is not a positive id."],
    learn=["Path and query validation", "422 versus 404"], limits="FastAPI is not installed; you write the function behind the route, following its status codes and error shape.")

add("python", "py-sqlalchemy-unit-of-work", "hard", "Commit the Order and Its Lines Together",
    ticket="The order service leaves orders with no lines in the database when one line is invalid.",
    task="Write save_order(conn, customer, lines) for an sqlite3 connection: insert one row in orders(id, customer) and a row per (sku, qty) in order_lines(order_id, sku, qty) in one transaction, with bound parameters, and return the order id. If anything fails, nothing is kept and the error comes out.",
    starter="""
    def save_order(conn, customer, lines):
        order_id = conn.execute(f"INSERT INTO orders (customer) VALUES ('{customer}')").lastrowid
        conn.commit()
        for sku, qty in lines:
            conn.execute("INSERT INTO order_lines VALUES (?, ?, ?)", (order_id, sku, qty))
        conn.commit()
        return order_id
    """,
    solution="""
    def save_order(conn, customer, lines):
        with conn:
            order_id = conn.execute("INSERT INTO orders (customer) VALUES (?)", (customer,)).lastrowid
            conn.executemany("INSERT INTO order_lines VALUES (?, ?, ?)", [(order_id, sku, qty) for sku, qty in lines])
        return order_id
    """,
    prelude="""
    import sqlite3
    conn = sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE orders (id INTEGER PRIMARY KEY, customer TEXT)')
    conn.execute('CREATE TABLE order_lines (order_id INTEGER, sku TEXT, qty INTEGER CHECK (qty > 0))')
    conn.commit()
    def count(t):
        return conn.execute('SELECT COUNT(*) FROM ' + t).fetchone()[0]
    """,
    visible=[("saves", "oid = save_order(conn, 'acme', [('a', 1), ('b', 2)])\nassert count('orders') == 1 and count('order_lines') == 2 and oid == 1")],
    hidden=[("a bad line keeps nothing", """
    try:
        save_order(conn, 'acme', [('a', 1), ('b', 0)])
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError('the error was swallowed')
    assert count('orders') == 0 and count('order_lines') == 0
    """), ("a quote in the name", "save_order(conn, \"O'Brien\", [])\nassert conn.execute('SELECT customer FROM orders').fetchone()[0] == \"O'Brien\"")],
    hints=["What is already saved when the second line fails?", "One commit at the end, and rollback on error.", "`with conn:` commits or rolls back for you.", "Use ? parameters for the customer too. Never build that query by joining strings."],
    learn=["Unit of work", "Bound parameters"], limits="SQLAlchemy is not installed; this is the same unit of work written with sqlite3.")

add("python", "py-pydantic-model-validation", "medium", "Reject Bad Server Requests at the Door",
    ticket="A provisioning request with cpus='lots' reached the worker and crashed it.",
    task="Write the dataclass ServerRequest(name, cpus, env='dev') that validates in __post_init__: name matches [a-z][a-z0-9-]{2,30}; cpus is an int from 1 to 64 (a digit string is converted, a bool or float is refused); env is 'dev' or 'prod'. Raise ValueError whose message lists every bad field name.",
    starter="""
    from dataclasses import dataclass

    @dataclass
    class ServerRequest:
        name: str
        cpus: int
        env: str = "dev"
    """,
    solution="""
    import re
    from dataclasses import dataclass

    @dataclass
    class ServerRequest:
        name: str
        cpus: int
        env: str = "dev"

        def __post_init__(self):
            bad = []
            if not isinstance(self.name, str) or not re.fullmatch(r"[a-z][a-z0-9-]{2,30}", self.name):
                bad.append("name")
            if isinstance(self.cpus, str) and self.cpus.isdigit():
                self.cpus = int(self.cpus)
            if type(self.cpus) is not int or not 1 <= self.cpus <= 64:
                bad.append("cpus")
            if self.env not in ("dev", "prod"):
                bad.append("env")
            if bad:
                raise ValueError("invalid: " + ", ".join(bad))
    """,
    prelude="""
    def errors(**kw):
        try:
            ServerRequest(**kw)
        except ValueError as e:
            return str(e)
        return ''
    """,
    visible=[("converts digits", "assert ServerRequest('web-01', '4').cpus == 4")],
    hidden=[("lists every bad field", "m = errors(name='X', cpus='lots', env='qa')\nassert 'name' in m and 'cpus' in m and 'env' in m"),
            ("strict types", "assert errors(name='web-01', cpus=True) and errors(name='web-01', cpus=2.5) and errors(name='web-01', cpus=65)"),
            ("a good one", "assert errors(name='db-prod', cpus=64, env='prod') == ''")],
    hints=["__post_init__ runs after the generated __init__.", "Collect the bad fields, raise once. The caller then sees every problem in one reply.", "bool is a subclass of int: compare type().", "Convert digit strings first, then check range."],
    learn=["Model validation as Pydantic does it"], limits="Pydantic is not installed; the rules are written by hand on a dataclass.")

# ------------------------------------------------------------------------------------------------ Data science (what pandas and matplotlib do, by hand)

_NOTE = "pandas and matplotlib are not installed; you write the operation itself, with the same meaning."

add("data-science", "ds-groupby-missing-values", "medium", "Average Latency per Host Ignoring Missing Samples",
    ticket="The latency report shows web-prod-02 as fastest because missing samples were counted as zero.",
    task="Write mean_by(rows, key, value): the mean of value per key, skipping rows whose value is None (pandas groupby().mean()). A group with no values gives None. Keys come out sorted.",
    starter="""
    def mean_by(rows, key, value):
        out = {}
        for r in rows:
            out.setdefault(r[key], []).append(r[value] or 0)
        return {k: sum(v) / len(v) for k, v in out.items()}
    """,
    solution="""
    def mean_by(rows, key, value):
        groups = {}
        for r in rows:
            groups.setdefault(r[key], [])
            if r[value] is not None:
                groups[r[key]].append(r[value])
        return {k: (sum(v) / len(v) if v else None) for k, v in sorted(groups.items())}
    """,
    visible=[("skips None", "assert mean_by([{'h': 'a', 'ms': 10}, {'h': 'a', 'ms': None}], 'h', 'ms') == {'a': 10}")],
    hidden=[("zero is a value", "assert mean_by([{'h': 'a', 'ms': 0}, {'h': 'a', 'ms': 10}], 'h', 'ms') == {'a': 5}"),
            ("empty group and order", "got = mean_by([{'h': 'b', 'ms': None}, {'h': 'a', 'ms': 2}], 'h', 'ms')\nassert list(got) == ['a', 'b'] and got['b'] is None")],
    hints=["`or 0` turns a missing sample into a real zero.", "Keep the group even when it has no values.", "Filter on `is not None`, so that a zero is kept.", "Return None for an empty list, and sort the keys."],
    learn=["Missing values in aggregations"], limits=_NOTE)

add("data-science", "ds-left-join-one-to-many", "medium", "The Revenue Total Doubled After a Join",
    ticket="Joining orders to the customer table doubled the revenue of some customers.",
    task="Write left_join(orders, customers, key) like pandas merge(how='left', validate='many_to_one'): every order appears once, with the customer's columns added (or none when unmatched). Raise ValueError if the customer table repeats a key.",
    starter="""
    def left_join(orders, customers, key):
        return [{**o, **c} for o in orders for c in customers if o[key] == c[key]]
    """,
    solution="""
    def left_join(orders, customers, key):
        table = {}
        for c in customers:
            if c[key] in table:
                raise ValueError(f"duplicate key {c[key]!r}")
            table[c[key]] = c
        return [{**o, **table.get(o[key], {})} for o in orders]
    """,
    prelude="orders = [{'cid': 1, 'eur': 5}, {'cid': 2, 'eur': 7}, {'cid': 9, 'eur': 1}]",
    visible=[("keeps unmatched orders", "assert len(left_join(orders, [{'cid': 1, 'name': 'a'}], 'cid')) == 3")],
    hidden=[("adds columns", "assert left_join(orders, [{'cid': 2, 'name': 'b'}], 'cid')[1] == {'cid': 2, 'eur': 7, 'name': 'b'}"),
            ("refuses duplicate keys", """
    try:
        left_join(orders, [{'cid': 1}, {'cid': 1}], 'cid')
    except ValueError:
        pass
    else:
        raise AssertionError('a duplicate key would multiply rows')
    """)],
    hints=["An inner join drops orders, and repeated keys multiply them.", "Build a lookup from key to one customer.", "Detect a second row with the same key. A plain lookup table would silently keep only one of them.", "Iterate orders, not pairs. Then attach every matching row to each order, or none."],
    learn=["Join types and cardinality"], limits=_NOTE)

add("data-science", "ds-pivot-table-sum", "easy", "Build the Region by Month Table",
    ticket="Finance wants one row per region and one column per month, with zero where nothing was sold.",
    task="Write pivot(rows): from dicts with region, month and eur, return {region: {month: total}} where every region has every month seen anywhere (0 if none).",
    starter="""
    def pivot(rows):
        out = {}
        for r in rows:
            out.setdefault(r["region"], {})[r["month"]] = r["eur"]
        return out
    """,
    solution="""
    def pivot(rows):
        months = sorted({r["month"] for r in rows})
        out = {}
        for r in rows:
            row = out.setdefault(r["region"], dict.fromkeys(months, 0))
            row[r["month"]] += r["eur"]
        return out
    """,
    prelude="rows = [{'region': 'eu', 'month': '01', 'eur': 5}, {'region': 'eu', 'month': '01', 'eur': 4}, {'region': 'us', 'month': '02', 'eur': 3}]",
    visible=[("sums repeats", "assert pivot(rows)['eu']['01'] == 9")],
    hidden=[("fills gaps", "assert pivot(rows) == {'eu': {'01': 9, '02': 0}, 'us': {'01': 0, '02': 3}}"), ("empty", "assert pivot([]) == {}")],
    hints=["Assigning keeps only the last row. Two rows with the same row and column key need to be added together.", "Find all the months before building the rows.", "dict.fromkeys(months, 0) is a zeroed row.", "Add with +=. Start each cell at zero before adding to it."],
    learn=["Pivot tables and fill values"], limits=_NOTE)

add("data-science", "ds-resample-hourly-gaps", "medium", "Show the Hours With No Requests",
    ticket="The traffic chart hid a two hour outage by joining the points on either side.",
    task="Write hourly(events): events are ISO timestamps 'YYYY-MM-DDTHH:MM:SS'. Return [(hour 'YYYY-MM-DDTHH', count)] for every hour from the first to the last, including zeros (pandas resample('h').size()).",
    starter="""
    def hourly(events):
        out = {}
        for e in events:
            out[e[:13]] = out.get(e[:13], 0) + 1
        return sorted(out.items())
    """,
    solution="""
    from collections import Counter
    from datetime import datetime, timedelta

    def hourly(events):
        if not events:
            return []
        counts = Counter(e[:13] for e in events)
        at = datetime.strptime(min(counts), "%Y-%m-%dT%H")
        end = datetime.strptime(max(counts), "%Y-%m-%dT%H")
        out = []
        while at <= end:
            key = at.strftime("%Y-%m-%dT%H")
            out.append((key, counts[key]))
            at += timedelta(hours=1)
        return out
    """,
    visible=[("counts", "assert hourly(['2027-01-01T10:05:00', '2027-01-01T10:59:00']) == [('2027-01-01T10', 2)]")],
    hidden=[("gap is zero", "assert hourly(['2027-01-01T13:00:00', '2027-01-01T10:00:00']) == [('2027-01-01T10', 1), ('2027-01-01T11', 0), ('2027-01-01T12', 0), ('2027-01-01T13', 1)]"),
            ("across midnight", "assert [h for h, _ in hourly(['2027-01-01T23:10:00', '2027-01-02T01:00:00'])] == ['2027-01-01T23', '2027-01-02T00', '2027-01-02T01']"),
            ("empty", "assert hourly([]) == []")],
    hints=["Hours with no event never appear in the counts.", "Walk from the first hour to the last. Step one hour at a time, including hours that have no rows.", "datetime plus timedelta(hours=1). Use it to move from one hour bucket to the next.", "Look up each hour in a Counter. A Counter returns zero for an hour it never saw."],
    learn=["Resampling a time series"], limits=_NOTE)

add("data-science", "ds-histogram-bins", "easy", "Fix the Histogram That Loses the Slowest Request",
    ticket="The response time histogram never shows the slowest request.",
    task="Write histogram(values, bins): equal width bins from min to max; return (edges, counts) with bins+1 edges. Each bin includes its left edge, and the last one also includes the maximum, as matplotlib hist does. All values equal: one bin holds them all in bin 0.",
    starter="""
    def histogram(values, bins):
        lo, hi = min(values), max(values)
        width = (hi - lo) / bins
        edges = [lo + i * width for i in range(bins + 1)]
        counts = [sum(edges[i] <= v < edges[i + 1] for v in values) for i in range(bins)]
        return edges, counts
    """,
    solution="""
    def histogram(values, bins):
        lo, hi = min(values), max(values)
        width = (hi - lo) / bins
        edges = [lo + i * width for i in range(bins + 1)]
        counts = [0] * bins
        for v in values:
            counts[min(int((v - lo) / width), bins - 1) if width else 0] += 1
        return edges, counts
    """,
    visible=[("the maximum is counted", "assert histogram([0, 1, 2, 10], 5)[1] == [2, 1, 0, 0, 1]")],
    hidden=[("edges", "assert histogram([0, 10], 2) == ([0, 5, 10], [1, 1])"), ("all equal", "assert histogram([3, 3, 3], 4)[1] == [3, 0, 0, 0]"),
            ("every value counted", "assert sum(histogram(list(range(101)), 7)[1]) == 101")],
    hints=["Which bin holds a value equal to max? Work out the index that your formula gives for the largest value.", "The last bin is closed on the right. Clamp the index so the largest value lands in the final bin.", "Compute each value's bin index and cap it.", "Handle width 0. When every value is equal, avoid dividing by zero."],
    learn=["Histogram bin edges"], limits=_NOTE)

add("data-science", "ds-scaling-leakage", "hard", "The Model Looked Better Than It Was",
    ticket="A capacity model scored well offline and badly in production: the scaling used the test data.",
    task="Write scale_split(train, test): standardise both lists with the mean and population standard deviation of train only; return (scaled_train, scaled_test). A zero deviation gives zeros for values equal to the mean and uses 1 as the divisor.",
    starter="""
    from statistics import mean, pstdev

    def scale_split(train, test):
        both = train + test
        m, s = mean(both), pstdev(both)
        return [(x - m) / s for x in train], [(x - m) / s for x in test]
    """,
    solution="""
    from statistics import mean, pstdev

    def scale_split(train, test):
        m, s = mean(train), pstdev(train) or 1
        return [(x - m) / s for x in train], [(x - m) / s for x in test]
    """,
    visible=[("train is centred", "a, _ = scale_split([1, 3], [100])\nassert a == [-1.0, 1.0]")],
    hidden=[("test uses train statistics", "assert scale_split([1, 3], [5])[1] == [3.0]"), ("test does not move train", "assert scale_split([1, 3], [5])[0] == scale_split([1, 3], [5000])[0]"),
            ("constant feature", "assert scale_split([4, 4], [4, 6]) == ([0, 0], [0, 2])")],
    hints=["What do you know at prediction time? Statistics taken from the test rows would not be available then.", "Fit on train, apply to both. The mean and deviation must come from the training rows only.", "Never mix test values into mean or deviation.", "pstdev(train) or 1. This guards against a column whose training values are all equal."],
    learn=["Data leakage", "Fit and transform"], limits="scikit-learn is not needed: this is what StandardScaler fit and transform do.")
