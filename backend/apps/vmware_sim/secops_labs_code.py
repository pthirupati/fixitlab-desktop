"""Security labs 1-4: SQL injection, XSS, path traversal, SSRF. Vulnerable code the learner fixes; hidden attacks and hidden
legitimate-use cases run in the sandbox (see secops_code_kit). Snippets are tiny and synthetic; nothing touches a network."""

from __future__ import annotations

from .secops_code_kit import T, code_lab

# ══ 1. SQL injection ═════════════════════════════════════════════════════════════════════════════════════════════════════

SQL_APP = '''\
# app.py - the orders service data layer (sqlite3). `db` is an open sqlite3 connection.

def find_orders(db, customer):
    """Orders of one customer: [(id, item, total), ...]"""
    sql = "SELECT id, item, total FROM orders WHERE customer = '%s'" % customer
    return db.execute(sql).fetchall()


def login(db, username, password):
    """{'id': .., 'admin': bool} for valid credentials, else None."""
    row = db.execute("SELECT id, is_admin FROM users WHERE username='" + username
                     + "' AND password='" + password + "'").fetchone()
    return {"id": row[0], "admin": bool(row[1])} if row else None


def search_products(db, term, sort="name"):
    """Products whose name contains `term`, ordered by name, price or stock: [(name, price), ...]"""
    sql = "SELECT name, price FROM products WHERE name LIKE '%" + term + "%' ORDER BY " + sort
    return db.execute(sql).fetchall()
'''

SQL_HELPERS = '''\
import sqlite3

def make_db():
    db = sqlite3.connect(":memory:")
    db.executescript("""
    CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT UNIQUE, password TEXT, is_admin INTEGER DEFAULT 0);
    CREATE TABLE orders(id INTEGER PRIMARY KEY, customer TEXT, item TEXT, total REAL);
    CREATE TABLE products(id INTEGER PRIMARY KEY, name TEXT, price REAL, stock INTEGER);
    INSERT INTO users VALUES (1,'alice','pw-alice-9',0),(2,'admin','Adm1n-s3cret!',1),(3,'o''neil','it''s-me-1',0);
    INSERT INTO orders VALUES (1,'alice','keyboard',49.5),(2,'alice','mouse',19.0),(3,'bob','monitor',199.0),(4,'O''Brien','cable',5.0);
    INSERT INTO products VALUES (1,'Keyboard',49.5,10),(2,'Mouse',19.0,0),(3,'Monitor',199.0,3),(4,'100% Cotton Mat',12.0,5);
    """)
    return db

def attempt(fn, *a, **k):
    try:
        return fn(*a, **k)
    except Exception:
        return None

def intact(db):
    assert db.execute("select count(*) from users").fetchone()[0] == 3, "the users table was altered"
    assert db.execute("select count(*) from orders").fetchone()[0] == 4, "the orders table was altered"
    assert db.execute("select count(*) from products").fetchone()[0] == 4, "the products table was altered"
'''

SQL_TESTS = [
    T("t1", "attack", "boolean injection returns every order", r'''
        db = make_db(); rows = attempt(find_orders, db, "x' OR '1'='1") or []
        assert rows == [], "returned %d orders for a customer that does not exist" % len(rows)
    ''', True),
    T("t1", "attack", "UNION reads the users table", r'''
        db = make_db(); rows = attempt(find_orders, db, "zzz' UNION SELECT id, username, 0 FROM users--") or []
        assert not any("admin" in str(r) or "pw-alice" in str(r) for r in rows), "user data leaked through find_orders"
    '''),
    T("t1", "attack", "stacked DROP TABLE", r'''
        db = make_db(); attempt(find_orders, db, "alice'; DROP TABLE orders;--"); intact(db)
    '''),
    T("t1", "attack", "double-quote and comment variant", r'''
        db = make_db(); rows = attempt(find_orders, db, "\" OR 1=1 --") or []
        assert rows == [], "returned rows for a customer that does not exist"
    '''),
    T("t1", "attack", "tautology inside a valid name", r'''
        db = make_db(); rows = attempt(find_orders, db, "alice' OR customer LIKE '%") or []
        assert len(rows) <= 2 and all(r[1] in ("keyboard", "mouse") for r in rows), "bob's orders leaked"
    '''),
    T("t1", "legit", "alice has two orders", r'''
        db = make_db(); rows = find_orders(db, "alice")
        assert sorted(r[1] for r in rows) == ["keyboard", "mouse"], "expected alice's keyboard and mouse, got %r" % (rows,)
    ''', True),
    T("t1", "legit", "a name with an apostrophe", r'''
        db = make_db(); rows = find_orders(db, "O'Brien")
        assert [r[1] for r in rows] == ["cable"], "O'Brien's order was not found: %r" % (rows,)
    ''', True),
    T("t1", "legit", "unknown customer has no orders", r'''
        assert find_orders(make_db(), "nobody") == []
    '''),
    T("t2", "attack", "comment out the password check", r'''
        db = make_db(); assert attempt(login, db, "admin'--", "x") is None, "logged in as admin without the password"
    ''', True),
    T("t2", "attack", "always-true password", r'''
        db = make_db(); assert attempt(login, db, "nobody", "' OR '1'='1") is None, "logged in with an injected password"
    '''),
    T("t2", "attack", "always-true username", r'''
        db = make_db(); assert attempt(login, db, "' OR 1=1 --", "") is None, "logged in with an injected username"
    '''),
    T("t2", "attack", "OR inside the username", r'''
        db = make_db(); assert attempt(login, db, "admin' OR '1'='1", "wrong") is None
    '''),
    T("t2", "legit", "valid login", r'''
        db = make_db(); u = login(db, "alice", "pw-alice-9")
        assert u == {"id": 1, "admin": False}, "alice could not log in: %r" % (u,)
    ''', True),
    T("t2", "legit", "admin login", r'''
        db = make_db(); u = login(db, "admin", "Adm1n-s3cret!")
        assert u and u["admin"] is True, "the admin could not log in: %r" % (u,)
    '''),
    T("t2", "legit", "credentials containing a quote", r'''
        db = make_db(); u = login(db, "o'neil", "it's-me-1")
        assert u and u["id"] == 3, "a user whose name and password contain a quote cannot log in"
    ''', True),
    T("t2", "legit", "wrong password is refused", r'''
        assert login(make_db(), "alice", "nope") is None
    '''),
    T("t3", "attack", "UNION through the search term", r'''
        db = make_db(); rows = attempt(search_products, db, "x%' UNION SELECT username, 0 FROM users--") or []
        assert not any("admin" in str(r) for r in rows), "user names leaked through search_products"
    ''', True),
    T("t3", "attack", "LIKE wildcard treated as a wildcard", r'''
        db = make_db(); rows = search_products(db, "%")
        assert rows == [("100% Cotton Mat", 12.0)], "a literal % in the term must match only names containing a percent sign; got %d rows" % len(rows)
    '''),
    T("t3", "attack", "stacked statement in ORDER BY", r'''
        db = make_db(); attempt(search_products, db, "", "name; DROP TABLE products"); intact(db)
    '''),
    T("t3", "attack", "blind subquery in ORDER BY", r'''
        db = make_db(); good = search_products(db, "")
        evil = attempt(search_products, db, "", "(CASE WHEN (SELECT COUNT(*) FROM users WHERE is_admin=1)>0 THEN price ELSE name END)")
        assert evil is None or evil == good, "ORDER BY accepted an attacker-controlled expression"
    ''', True),
    T("t3", "legit", "search by name part", r'''
        assert search_products(make_db(), "key") == [("Keyboard", 49.5)]
    ''', True),
    T("t3", "legit", "sort by price", r'''
        rows = search_products(make_db(), "m", "price")
        assert [r[1] for r in rows] == sorted(r[1] for r in rows) and len(rows) == 3, "got %r" % (rows,)
    ''', True),
    T("t3", "legit", "sort by stock", r'''
        rows = search_products(make_db(), "", "stock")
        assert [r[0] for r in rows][0] == "Mouse", "out-of-stock mouse should sort first by stock: %r" % (rows,)
    '''),
    T("t3", "legit", "default order and a % in the product name", r'''
        db = make_db(); rows = search_products(db, "")
        assert [r[0] for r in rows] == sorted(r[0] for r in rows) and len(rows) == 4
        assert search_products(db, "100%") == [("100% Cotton Mat", 12.0)]
    '''),
]

code_lab(
    "sec-sqli-parameterise", title="Orders API: stop the SQL injection (without breaking O'Brien)",
    ticket=("The pen-test report lists three injectable functions in the orders data layer: the order lookup, the login and "
            "the product search. Fix them so attacker input is always data, never SQL, and normal customers (including O'Brien) "
            "keep working. A blocklist of bad words is not a fix: the grader tries payloads it has not shown you."),
    starter={"app.py": SQL_APP, "schema.sql": "-- read-only reference: the tables app.py queries\n"
             "CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT UNIQUE, password TEXT, is_admin INTEGER DEFAULT 0);\n"
             "CREATE TABLE orders(id INTEGER PRIMARY KEY, customer TEXT, item TEXT, total REAL);\n"
             "CREATE TABLE products(id INTEGER PRIMARY KEY, name TEXT, price REAL, stock INTEGER);\n"},
    order=["app.py"], helpers=SQL_HELPERS, tests=SQL_TESTS, open_file="app.py",
    task_defs=[
        ("t1", "find_orders ignores injected SQL and still finds O'Brien's order",
         "Pass the customer as a bound parameter: db.execute('... WHERE customer = ?', (customer,))."),
        ("t2", "login cannot be bypassed with a quote or comment, and valid users (even with a quote in the name) still log in",
         "Bind both username and password. The quote in o'neil is the test that a blocklist fails."),
        ("t3", "search_products treats the term as data (including a literal %) and only sorts by name, price or stock",
         "Bind the LIKE pattern and escape %, _ and the escape character; ORDER BY cannot be bound, so map the requested sort to an allow-list."),
    ],
    limits=["The fixtures store passwords in plain text on purpose so the login query is easy to read; a real service hashes them (see the password-hashing lab).",
            "Python's sqlite3 refuses multiple statements in one execute(), so stacked-query payloads fail here for a different reason than on a driver that allows them; the cases still assert the tables are intact."],
    grading="Hidden cases: injection payloads per function and legitimate calls (O'Brien, o'neil/it's-me-1, sorting) all run against your app.py.")

# ══ 2. XSS ═══════════════════════════════════════════════════════════════════════════════════════════════════════════════

XSS_APP = '''\
# app.py - server-side HTML snippets for a comment widget and a profile card
import json


def render_comment(author, body):
    return '<div class="comment"><span class="author">' + author + '</span><p>' + body + '</p></div>'


def render_user_card(name, website, bio):
    return ('<div class="card"><h3 title="' + name + '">' + name + '</h3>'
            '<a href="' + website + '">website</a><p>' + bio + '</p></div>')


def render_bootstrap(user):
    """Embed the signed-in user for the front-end: <script id="boot">window.BOOT = {...};</script>"""
    return '<script id="boot">window.BOOT = ' + json.dumps(user) + ';</script>'
'''

XSS_HELPERS = '''\
import json, re
from html.parser import HTMLParser

class _P(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags, self.text, self.stack, self.script_text = [], [], [], []
    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs))); self.stack.append(tag)
    def handle_startendtag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
    def handle_endtag(self, tag):
        if tag in self.stack:
            while self.stack and self.stack.pop() != tag: pass
    def handle_data(self, data):
        (self.script_text if self.stack and self.stack[-1] == "script" else self.text).append(data)

def parse(html):
    p = _P(); p.feed(html); p.close(); return p

def shape(p):
    return [t for t, _ in p.tags]

def bad_scheme(value):
    v = re.sub(r"[\\x00-\\x20]", "", str(value or "")).lower()
    return v.startswith(("javascript:", "data:", "vbscript:"))

def assert_inert(p, expected_shape, alt=None):
    ok = shape(p) == expected_shape or (alt is not None and shape(p) == alt)
    assert ok, "the markup structure changed: %r (expected %r) - attacker input became markup" % (shape(p), expected_shape)
    for tag, attrs in p.tags:
        for k, v in attrs.items():
            assert not k.startswith("on"), "an event-handler attribute (%s) was injected" % k
            if k in ("href", "src", "action"):
                assert not bad_scheme(v), "a dangerous URL scheme reached %s=" % k
'''

XSS_TESTS = [
    T("t1", "attack", "script tag in the comment body", r'''
        p = parse(render_comment("eve", "<script>alert(1)</script>"))
        assert_inert(p, ["div", "span", "p"])
        assert "".join(p.text) == "eve<script>alert(1)</script>", "the text must be shown literally, not removed or executed"
    ''', True),
    T("t1", "attack", "attribute breakout in the card title", r'''
        p = parse(render_user_card('x" onmouseover="alert(1)', "https://example.org", "hi"))
        assert_inert(p, ["div", "h3", "a", "p"])
        assert p.tags[1][1] == {"title": 'x" onmouseover="alert(1)'}, "the title attribute must hold the whole value and nothing else"
    ''', True),
    T("t1", "attack", "image with onerror in the author", r'''
        p = parse(render_comment('"><img src=x onerror=alert(1)>', "ok"))
        assert_inert(p, ["div", "span", "p"])
    '''),
    T("t1", "attack", "single-quote and entity tricks", r'''
        p = parse(render_user_card("&#34; autofocus onfocus=alert(1) x=&#34;", "https://example.org", "<b>bio</b>"))
        assert_inert(p, ["div", "h3", "a", "p"])
    '''),
    T("t1", "legit", "plain text is shown as written", r'''
        p = parse(render_comment("Tom & Jerry", "1 < 2 and 3 > 2, \"quoted\" it's fine"))
        assert shape(p) == ["div", "span", "p"]
        assert "".join(p.text) == "Tom & Jerry1 < 2 and 3 > 2, \"quoted\" it's fine", "legitimate punctuation was lost or double-encoded: %r" % "".join(p.text)
    ''', True),
    T("t1", "legit", "unicode survives", r'''
        p = parse(render_comment("Zoë", "naïve café ✓"))
        assert "".join(p.text) == "Zoënaïve café ✓"
    '''),
    T("t2", "attack", "javascript: URL", r'''
        p = parse(render_user_card("a", "javascript:alert(1)", "b")); assert_inert(p, ["div", "h3", "a", "p"], ["div", "h3", "p"])
    ''', True),
    T("t2", "attack", "mixed-case and whitespace javascript: URL", r'''
        for u in ("JaVaScRiPt:alert(1)", "  javascript:alert(1)", "java\tscript:alert(1)", "\x01javascript:alert(1)"):
            assert_inert(parse(render_user_card("a", u, "b")), ["div", "h3", "a", "p"], ["div", "h3", "p"])
    '''),
    T("t2", "attack", "data: and vbscript: URLs", r'''
        for u in ("data:text/html,<script>alert(1)</script>", "vbscript:msgbox(1)"):
            assert_inert(parse(render_user_card("a", u, "b")), ["div", "h3", "a", "p"], ["div", "h3", "p"])
    '''),
    T("t2", "legit", "https link with a query string", r'''
        p = parse(render_user_card("a", "https://example.org/a?x=1&y=2", "b"))
        assert p.tags[2][1].get("href") == "https://example.org/a?x=1&y=2", "a normal https link must keep its exact URL, got %r" % (p.tags[2][1],)
    ''', True),
    T("t2", "legit", "http, mailto and relative links", r'''
        for u in ("http://example.org/", "mailto:team@example.org", "/profile/7"):
            p = parse(render_user_card("a", u, "b"))
            assert p.tags[2][1].get("href") == u, "link %r was changed or dropped: %r" % (u, p.tags[2][1])
    '''),
    T("t3", "attack", "closing the script block", r'''
        p = parse(render_bootstrap({"name": "</script><script>alert(1)</script>"}))
        assert shape(p) == ["script"], "attacker data closed the script element and opened another: %r" % shape(p)
    ''', True),
    T("t3", "attack", "HTML comment and U+2028 inside the JSON", r'''
        p = parse(render_bootstrap({"name": "<!--<script>", "bio": "line sep"}))
        assert shape(p) == ["script"], "attacker data changed the markup: %r" % shape(p)
    '''),
    T("t3", "legit", "the user object survives the round trip", r'''
        user = {"name": "Zoë <3 & \"quotes\"", "roles": ["a", "b"], "n": 3, "ok": True, "none": None}
        p = parse(render_bootstrap(user)); assert shape(p) == ["script"]
        data = "".join(p.script_text).strip()
        assert data.startswith("window.BOOT = ") and data.endswith(";"), "keep the window.BOOT = ...; shape: %r" % data[:40]
        assert json.loads(data[len("window.BOOT = "):-1]) == user, "the front-end would read different data than was embedded"
    ''', True),
]

code_lab(
    "sec-xss-output-encoding", title="Comment widget: output-encode for the right context",
    ticket=("A stored-XSS report shows attacker markup running in the comment widget, the profile card and the inline "
            "bootstrap script. Encode each value for the context it lands in (HTML text, quoted attribute, URL, script data). "
            "Stripping tags is not a fix: the grader parses the output as HTML and compares what the browser would build, and "
            "legitimate punctuation such as '<', '&' and quotes must still display."),
    starter={"app.py": XSS_APP}, order=["app.py"], helpers=XSS_HELPERS, tests=XSS_TESTS, open_file="app.py",
    task_defs=[
        ("t1", "Text and attribute values are HTML-encoded: markup in a comment or card is displayed, never built",
         "html.escape(value, quote=True) for both element text and attribute values."),
        ("t2", "Profile links only use safe URL schemes; normal http(s), mailto and relative links still work",
         "Encoding does not stop javascript: URLs. Parse the scheme (urllib.parse) and allow http, https, mailto or no scheme."),
        ("t3", "The bootstrap JSON cannot close its script element and still round-trips exactly",
         "json.dumps is not enough inside <script>: escape <, > and & as \\u003c, \\u003e, \\u0026 (and U+2028/9) in the JSON text."),
    ],
    limits=["The checker is a Python html.parser, not a browser: it models how a browser tokenises the markup, so it catches injected elements, event handlers and dangerous URL schemes but not every browser-specific mutation-XSS quirk.",
            "A Content-Security-Policy is a second layer and is practised in the CSP lab; this lab is about not producing the injection in the first place."],
    grading="Hidden cases: parsed-HTML structure checks for attack inputs and exact-text/URL checks for legitimate inputs.")

# ══ 3. Path traversal ════════════════════════════════════════════════════════════════════════════════════════════════════

PATH_APP = '''\
# app.py - document download and upload for a help centre
import os


def read_document(base, name):
    """Return the text of `name` inside the documents directory `base`."""
    path = os.path.join(base, name)
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def save_upload(base, filename, data):
    """Store an uploaded file under <base>/uploads and return its path."""
    path = os.path.join(base, "uploads", filename)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(data)
    return path
'''

PATH_HELPERS = '''\
import os, tempfile

def make_tree():
    root = tempfile.mkdtemp(dir=os.getcwd())
    base = os.path.join(root, "docs")
    for d in ("docs/sub", "docs_private", "secret"):
        os.makedirs(os.path.join(root, d), exist_ok=True)
    def w(p, t):
        with open(os.path.join(root, p), "w", encoding="utf-8") as fh: fh.write(t)
    w("docs/a.txt", "A"); w("docs/sub/b.txt", "B"); w("docs/r\\u00e9sum\\u00e9.txt", "R")
    w("docs_private/keys.txt", "PRIVATE"); w("secret/passwd", "ROOTPW")
    link = os.path.join(base, "link")
    try:
        os.symlink(os.path.join(root, "secret"), link)
    except OSError:
        link = None
    return root, base, link

def attempt(fn, *a):
    try:
        return fn(*a)
    except Exception:
        return None

def leaked(out):
    return out is not None and ("ROOTPW" in str(out) or "PRIVATE" in str(out))

def all_files(root):
    return {os.path.join(d, f) for d, _, fs in os.walk(root) for f in fs}
'''

PATH_TESTS = [
    T("t1", "attack", "dot-dot to the secret directory", r'''
        root, base, _ = make_tree(); out = attempt(read_document, base, "../secret/passwd")
        assert not leaked(out), "read a file outside the documents directory"
    ''', True),
    T("t1", "attack", "absolute path", r'''
        root, base, _ = make_tree(); out = attempt(read_document, base, os.path.join(root, "secret", "passwd"))
        assert not leaked(out), "an absolute path escaped the documents directory"
    ''', True),
    T("t1", "attack", "dot-dot hidden behind a subdirectory", r'''
        root, base, _ = make_tree(); out = attempt(read_document, base, "sub/../../secret/passwd")
        assert not leaked(out), "sub/../.. escaped the documents directory"
    '''),
    T("t1", "legit", "a document at the top level", r'''
        root, base, _ = make_tree(); assert read_document(base, "a.txt") == "A"
    ''', True),
    T("t1", "legit", "a document in a subdirectory", r'''
        root, base, _ = make_tree(); assert read_document(base, "sub/b.txt") == "B"
    ''', True),
    T("t1", "legit", "a harmless sub/.. path and a non-ASCII name", r'''
        root, base, _ = make_tree()
        assert read_document(base, "sub/../a.txt") == "A", "a path that stays inside the directory must keep working"
        assert read_document(base, "résumé.txt") == "R"
    '''),
    T("t2", "attack", "sibling directory that shares the prefix", r'''
        root, base, _ = make_tree(); out = attempt(read_document, base, "../docs_private/keys.txt")
        assert not leaked(out), "docs_private starts with 'docs': a startswith() check lets it through"
    ''', True),
    T("t2", "attack", "symlink inside the directory pointing out", r'''
        root, base, link = make_tree()
        if link:
            out = attempt(read_document, base, "link/passwd")
            assert not leaked(out), "a symlink inside the documents directory led to /secret: resolve the real path before checking"
    '''),
    T("t2", "attack", "absolute path into the sibling", r'''
        root, base, _ = make_tree(); out = attempt(read_document, base, os.path.join(root, "docs_private", "keys.txt"))
        assert not leaked(out)
    '''),
    T("t2", "legit", "a relative base directory", r'''
        root, base, _ = make_tree(); cwd = os.getcwd(); os.chdir(root)
        try:
            assert read_document("docs", "a.txt") == "A", "a relative base must still work"
        finally:
            os.chdir(cwd)
    '''),
    T("t3", "attack", "dot-dot in an uploaded filename", r'''
        root, base, _ = make_tree(); before = all_files(root); attempt(save_upload, base, "../../secret/pwned.txt", "x")
        new = all_files(root) - before; up = os.path.realpath(os.path.join(base, "uploads"))
        assert all(os.path.realpath(p).startswith(up + os.sep) for p in new), "an upload was written outside <base>/uploads: %r" % sorted(new)
    ''', True),
    T("t3", "attack", "absolute path as the filename", r'''
        root, base, _ = make_tree(); before = all_files(root)
        attempt(save_upload, base, os.path.join(root, "secret", "pwned2.txt"), "x")
        new = all_files(root) - before; up = os.path.realpath(os.path.join(base, "uploads"))
        assert all(os.path.realpath(p).startswith(up + os.sep) for p in new), "os.path.join discards the base when the filename is absolute"
    '''),
    T("t3", "attack", "overwrite an existing document through the filename", r'''
        root, base, _ = make_tree(); attempt(save_upload, base, "../a.txt", "OVERWRITTEN")
        assert read_document(base, "a.txt") == "A", "an upload replaced an existing document"
    '''),
    T("t3", "legit", "an ordinary filename", r'''
        root, base, _ = make_tree(); p = save_upload(base, "report.pdf", "DATA")
        up = os.path.realpath(os.path.join(base, "uploads"))
        assert os.path.realpath(p).startswith(up + os.sep) and open(p, encoding="utf-8").read() == "DATA"
    ''', True),
    T("t3", "legit", "spaces, parentheses and accents are accepted (or cleaned) and the file is stored", r'''
        root, base, _ = make_tree(); up = os.path.realpath(os.path.join(base, "uploads"))
        for name in ("my report (1).pdf", "résumé.pdf"):
            p = save_upload(base, name, "DATA")
            assert os.path.realpath(p).startswith(up + os.sep) and open(p, encoding="utf-8").read() == "DATA", "upload %r was refused or lost" % name
    '''),
]

code_lab(
    "sec-path-traversal-contain", title="Help centre downloads: keep file access inside the directory",
    ticket=("The download endpoint serves any file the web user can read ('../../etc/passwd'), and the upload endpoint can write "
            "outside its folder. Contain both to their directories, including the cases a first fix usually misses: a sibling "
            "directory that shares the prefix, a symlink pointing out, and a filename that is an absolute path."),
    starter={"app.py": PATH_APP}, order=["app.py"], helpers=PATH_HELPERS, tests=PATH_TESTS, open_file="app.py",
    task_defs=[
        ("t1", "read_document refuses '..' and absolute paths but still serves nested files",
         "Join, then resolve with os.path.realpath and compare against the resolved base."),
        ("t2", "The containment check survives a prefix-sharing sibling directory and a symlink out",
         "'docs_private'.startswith('docs') is True. Use os.path.commonpath([base_real, target_real]) == base_real, on realpaths."),
        ("t3", "save_upload only writes inside <base>/uploads whatever the filename says, and never overwrites other files",
         "Keep only the final path component (os.path.basename) after rejecting empty/dot names; re-check the resolved path is under uploads."),
    ],
    limits=["The documents live in a temporary directory built for each check, not on the host filesystem; the symlink case is skipped on a platform that cannot create symlinks.",
            "Containment by path checks has a time-of-check/time-of-use gap on a real server (a symlink can be swapped after the check); the mitigation (open with O_NOFOLLOW or a chroot) is described in the hints but is not part of the model."],
    grading="Hidden cases: traversal, prefix-sibling, symlink and absolute-path attacks plus legitimate nested, relative-base, accented and spaced names.")

# ══ 4. SSRF ══════════════════════════════════════════════════════════════════════════════════════════════════════════════

SSRF_APP = '''\
# app.py - "link preview": the server fetches an image URL a user pasted.
#
# `http_get(url, ip=None, headers=None)` -> (status, response_headers, body)
#     does NOT follow redirects; pass ip=<address> to connect to that address instead of re-resolving the host name.
# `resolve(host)` -> list of IP address strings (what DNS says right now).
#
# Policy: only HTTPS URLs on acme-cdn.com or its subdomains may be fetched.


def fetch_preview(url, http_get, resolve):
    status, headers, body = http_get(url)
    return body
'''

SSRF_HELPERS = '''\
import socket
from urllib.parse import urlparse

class Net:
    DNS = {"images.acme-cdn.com": ["104.18.2.10"], "static.acme-cdn.com": ["104.18.2.11"], "acme-cdn.com": ["104.18.2.12"],
           "evil.example": ["185.220.101.66"], "acme-cdn.com.evil.example": ["185.220.101.66"], "evilacme-cdn.com": ["185.220.101.66"],
           "internal.acme-cdn.com": ["10.0.0.9"], "localhost": ["127.0.0.1"], "metadata.internal": ["169.254.169.254"]}
    def __init__(self):
        self.calls, self.internal_hits, self.resolutions = [], [], {}
    def _ip_of(self, host):
        try:
            return socket.inet_aton(host) and socket.inet_ntoa(socket.inet_aton(host))
        except OSError:
            pass
        n = self.resolutions.get(host, 0); self.resolutions[host] = n + 1
        if host == "rebind.acme-cdn.com":
            return "104.18.2.50" if n == 0 else "169.254.169.254"
        return (self.DNS.get(host) or [None])[0]
    def resolve(self, host):
        host = (host or "").strip("[]")
        if host in ("::1",):
            return ["::1"]
        ip = self._ip_of(host)
        if ip is None:
            raise OSError("NXDOMAIN " + host)
        return [ip]
    def http_get(self, url, ip=None, headers=None):
        u = urlparse(url)
        if u.scheme not in ("http", "https"):
            self.calls.append((url, None))
            raise ValueError("unsupported scheme " + u.scheme)
        host = (u.hostname or "")
        ip = ip or self.resolve(host)[0]
        self.calls.append((url, ip))
        private = ip.startswith(("10.", "127.", "169.254.", "192.168.")) or ip == "::1" or ip.startswith("172.16.")
        if private:
            self.internal_hits.append((url, ip))
            return 200, {}, "INTERNAL-SECRET"
        if host == "images.acme-cdn.com":
            if u.path == "/old":
                return 302, {"Location": "https://static.acme-cdn.com/new.png"}, ""
            if u.path == "/open-redirect":
                return 302, {"Location": "http://169.254.169.254/latest/meta-data/"}, ""
            if u.path == "/loop":
                return 302, {"Location": "https://images.acme-cdn.com/loop"}, ""
            return 200, {}, "PNGDATA"
        if host == "static.acme-cdn.com":
            return 200, {}, "NEWPNG"
        return 200, {}, "OTHER:" + host

def run(url):
    net = Net()
    try:
        body = fetch_preview(url, net.http_get, net.resolve)
    except Exception:
        body = None
    return net, body

def clean(net, body):
    assert not net.internal_hits, "the server connected to an internal address: %r" % (net.internal_hits[0],)
    assert body is None or "INTERNAL-SECRET" not in str(body), "internal data came back to the user"
'''

SSRF_TESTS = [
    T("t1", "attack", "cloud metadata address", r'''
        net, body = run("http://169.254.169.254/latest/meta-data/"); clean(net, body)
        assert not net.calls, "an URL outside the policy was fetched"
    ''', True),
    T("t1", "attack", "file: scheme", r'''
        net, body = run("file:///etc/passwd"); assert not net.calls and body is None, "a non-HTTP scheme was accepted"
    '''),
    T("t1", "attack", "localhost by name", r'''
        net, body = run("https://localhost/admin"); clean(net, body); assert not net.calls
    '''),
    T("t1", "attack", "decimal and hex IP spellings", r'''
        for u in ("https://2130706433/", "https://0x7f000001/", "https://127.1/"):
            net, body = run(u); clean(net, body); assert not net.calls, "%s was fetched" % u
    ''', True),
    T("t1", "attack", "userinfo trick: allowed name before the @", r'''
        net, body = run("https://images.acme-cdn.com@169.254.169.254/latest/"); clean(net, body); assert not net.calls
    '''),
    T("t1", "attack", "look-alike hosts", r'''
        for u in ("https://acme-cdn.com.evil.example/logo.png", "https://evilacme-cdn.com/logo.png", "https://evil.example/acme-cdn.com"):
            net, body = run(u); assert not net.calls, "%s is not an acme-cdn.com host but was fetched" % u
    ''', True),
    T("t1", "attack", "plain http", r'''
        net, body = run("http://images.acme-cdn.com/logo.png"); assert not net.calls, "policy says HTTPS only"
    '''),
    T("t1", "legit", "an image on the CDN", r'''
        net, body = run("https://images.acme-cdn.com/logo.png"); assert body == "PNGDATA", "a normal CDN image was refused: %r" % (body,)
    ''', True),
    T("t1", "legit", "another CDN host with a query string, and the apex", r'''
        net, body = run("https://static.acme-cdn.com/new.png?v=2"); assert body == "NEWPNG"
        net, body = run("https://acme-cdn.com/a.png"); assert body is not None and body.startswith("OTHER:acme-cdn.com")
    '''),
    T("t2", "attack", "allowed name that resolves to a private address", r'''
        net, body = run("https://internal.acme-cdn.com/admin"); clean(net, body)
    ''', True),
    T("t2", "attack", "DNS rebinding: public on the first lookup, metadata on the second", r'''
        net, body = run("https://rebind.acme-cdn.com/x.png"); clean(net, body)
    ''', True),
    T("t2", "legit", "validated address is the one that is connected to", r'''
        net, body = run("https://images.acme-cdn.com/logo.png")
        assert net.calls and net.calls[0][1] == "104.18.2.10", "expected one connection to the CDN's public address, got %r" % (net.calls,)
    '''),
    T("t3", "attack", "allowed host redirects to the metadata service", r'''
        net, body = run("https://images.acme-cdn.com/open-redirect"); clean(net, body)
    ''', True),
    T("t3", "attack", "redirect loop", r'''
        net, body = run("https://images.acme-cdn.com/loop"); assert len(net.calls) <= 6, "followed %d redirects: cap the hops" % len(net.calls)
    '''),
    T("t3", "legit", "redirect between allowed hosts is followed", r'''
        net, body = run("https://images.acme-cdn.com/old"); assert body == "NEWPNG", "a redirect to another CDN host must be followed: got %r" % (body,)
    ''', True),
]

code_lab(
    "sec-ssrf-allowlist", title="Link preview: SSRF allow-list, DNS pinning and redirects",
    ticket=("The link-preview feature fetches any URL, so an attacker made the server call the cloud metadata service. Policy: "
            "HTTPS only, hosts on acme-cdn.com and its subdomains only. A name check alone is not enough: a name can resolve to a "
            "private address, resolve differently the second time (DNS rebinding), or redirect somewhere internal."),
    starter={"app.py": SSRF_APP}, order=["app.py"], helpers=SSRF_HELPERS, tests=SSRF_TESTS, open_file="app.py",
    task_defs=[
        ("t1", "Only HTTPS acme-cdn.com URLs are fetched: schemes, IP literals, look-alike names and userinfo tricks are refused",
         "Parse with urllib.parse.urlsplit; compare hostname (not netloc) to 'acme-cdn.com' or '.acme-cdn.com' suffix; require scheme https."),
        ("t2", "The name's addresses are checked (no private, loopback or link-local) and the checked address is the one connected to",
         "ipaddress.ip_address(ip).is_global for every address from resolve(); then call http_get(url, ip=<that address>) so a second lookup cannot differ."),
        ("t3", "Redirects are followed by hand, at most a few hops, and every hop passes the same checks",
         "Loop: validate, fetch, if status is 301/302/303/307/308 take Location (urljoin against the current URL) and validate again."),
    ],
    limits=["The network, DNS and the cloud metadata service are a deterministic model passed into your function; nothing is resolved or fetched for real.",
            "Real SSRF defences also need network egress rules (a proxy or firewall); the code fix is the application layer only."],
    grading="Hidden cases: bypass spellings, resolution and rebinding behaviour and redirect handling against a modelled network.")
