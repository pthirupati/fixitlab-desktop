"""Java labs whose fault is in application source (checked as token streams; nothing is compiled or run)."""

from __future__ import annotations

import itertools
import re

from .practice_java_kit import Lab, Task, num, tokens

LABS: list = []


def lab(slug, title, ticket, files, fix, tasks, concept, evidence=None, keep=()):
    LABS.append(Lab(slug, title, ticket, files, fix, tuple(Task(*t) for t in tasks), concept, evidence or {}, tuple(keep)))


def src(path: str) -> str:
    return f"src/main/java/com/example/{path}.java"


def yml_value(f, key):
    return f.yml("src/main/resources/application.yml").get(key)


YML = "src/main/resources/application.yml"

# ── compile errors: judged against every valid minimal repair ────────────────
_APP = src("App")
_APP_BAD = """package com.example;

import java.util.ArrayList;

public class App {
    static double total(List<Double> prices) {
        double sum = 0;
        for (Double price : prices) {
            sum += price;
        }
        return sum;
    }

    public static void main(String[] args) {
        final int attempts = 0;
        List<Double> prices = new ArrayList<>();
        prices.add(9.5);
        prices.add(3.25);
        attempts++;
        String report = total(prices);
        System.out.println("total=" + report + " after " + attempts + " attempt(s)");
    }
}
"""
_IMPORTS = ["import java.util.ArrayList; import java.util.List;", "import java.util.*;", "import java.util.ArrayList; import java.util.*;"]
_FINAL = ["int attempts = 0;", "var attempts = 0;"]
_REPORT = ["double report = total(prices);", "var report = total(prices);", "Double report = total(prices);",
           "String report = String.valueOf(total(prices));", "String report = Double.toString(total(prices));", 'String report = "" + total(prices);']


def _split(text):
    s = " ".join(tokens(text))
    imports = frozenset(re.findall(r"import [^;]+;", s))
    return imports, " ".join(re.sub(r"import [^;]+;", "", s).split())


def _accepted():
    """Every combination of each error left alone or repaired in one of the valid ways."""
    out = []
    for imp, fin, rep in itertools.product(["import java.util.ArrayList;", *_IMPORTS], ["final int attempts = 0;", *_FINAL],
                                           ["String report = total(prices);", *_REPORT]):
        text = _APP_BAD.replace("import java.util.ArrayList;", imp).replace("final int attempts = 0;", fin).replace("String report = total(prices);", rep)
        out.append(_split(text))
    return out


_OK = _accepted()


def _has_any(f, options):
    imports, body = _split(f.text(_APP))
    return any(" ".join(tokens(o)) in body for o in options)


lab("sim-java-compile-error", "javac Compilation Error Blocking the Build",
    "The build stops with three compile errors in App.java. Fix each one with the smallest change that compiles; the program's "
    "behaviour (summing two prices and printing one attempt) must stay the same.",
    {_APP: _APP_BAD},
    {_APP: [("import java.util.ArrayList;\n", "import java.util.ArrayList;\nimport java.util.List;\n"),
            ("final int attempts = 0;", "int attempts = 0;"), ("String report = total(prices);", "double report = total(prices);")]},
    [("The List type is imported", _APP, lambda f: _split(f.text(_APP))[0] & {"import java . util . List ;", "import java . util . * ;"},
      "the imports at the top of the file (first javac error)", "add import java.util.List;"),
     ("The attempt counter can be incremented", _APP, lambda f: _has_any(f, _FINAL) and not f.java(_APP).has(r"final (?:int|var) attempts"), "the declaration of attempts (second error)",
      "remove the final modifier from attempts"),
     ("The type of report matches what total() returns", _APP, lambda f: _has_any(f, _REPORT), "the return type of total() (third error)",
      "declare report as double")],
    "javac reports missing symbols, assignments to final variables and incompatible types with the file and line; fix them from the top.",
    evidence={"logs/javac.log": "App.java:6: error: cannot find symbol\n  symbol: class List\nApp.java:19: error: cannot assign a value to final variable attempts\nApp.java:20: error: incompatible types: double cannot be converted to String\n3 errors\n"},
    keep=[("only the three errors may be changed; the rest of the program must stay as it was", lambda f: _split(f.text(_APP)) in _OK)])

# ── lock ordering ────────────────────────────────────────────────────────────
_TS = src("TransferService")
_SYNC = r"synchronized \( (\w+) \) \{ synchronized \( (\w+) \) \{ (.*?) \} \}"


def _ordered(f):
    body = f.java(_TS).body("transfer")
    pairs = re.findall(_SYNC, body)
    if len(pairs) != 1:
        return False
    a, b, _ = pairs[0]
    if a == b or {a, b} & {"from", "to"}:
        return False

    def ternary(name):
        m = re.search(rf"(?:Account|var)?\s?\b{name} = ([^;?]+?) \? (from|to) : (from|to) ;", body)
        return (m.group(1), m.group(2), m.group(3)) if m else None

    ta, tb = ternary(a), ternary(b)
    if ta and tb:
        return ta[0] == tb[0] and "getId" in ta[0] and ta[1] != ta[2] and (tb[1], tb[2]) == (ta[2], ta[1])
    m = re.search(r"if \( (.*?) \) \{ (\w+) = (from|to) ; (\w+) = (from|to) ; \} else \{ (\w+) = (from|to) ; (\w+) = (from|to) ; \}", body)
    if not m or "getId" not in m.group(1):
        return False
    then = {m.group(2): m.group(3), m.group(4): m.group(5)}
    other = {m.group(6): m.group(7), m.group(8): m.group(9)}
    return set(then) == set(other) == {a, b} and then[a] != then[b] and other[a] == then[b] and other[b] == then[a]


def _self(f):
    return re.search(r"if \( (?:from == to|to == from|from \. equals \( to \)|from \. getId \( \) == to \. getId \( \)|from \. getId \( \) \. equals \( to \. getId \( \) \)) \) \{? (?:throw|return)",
                     f.java(_TS).body("transfer"))


lab("sim-java-deadlock", "JVM Thread Deadlock Between Two Locks",
    "Transfers hang: one thread locks account A then B while another locks B then A. Make every transfer lock the two accounts "
    "in one global order by account id (keep per-account locking), and refuse a transfer from an account to itself.",
    {_TS: """package com.example;

public class TransferService {
    public void transfer(Account from, Account to, long cents) {
        synchronized (from) {
            synchronized (to) {
                from.debit(cents);
                to.credit(cents);
            }
        }
    }
}
"""},
    {_TS: [("        synchronized (from) {\n            synchronized (to) {\n",
            "        if (from == to) {\n            throw new IllegalArgumentException(\"same account\");\n        }\n        Account first = from.getId() < to.getId() ? from : to;\n        Account second = from.getId() < to.getId() ? to : from;\n        synchronized (first) {\n            synchronized (second) {\n")]},
    [("Both account locks are always taken in the same order, decided by id", _TS, _ordered,
      "which object each synchronized block locks, and whether that depends on the argument order",
      "pick first = from.getId() < to.getId() ? from : to and second as the other one, then synchronized (first) { synchronized (second) { ... } }"),
     ("A transfer to the same account is rejected before locking", _TS, _self, "the case where from and to are one object",
      "start transfer() with: if (from == to) { throw new IllegalArgumentException(\"same account\"); }")],
    "A deadlock needs a cycle of lock acquisition. A single global order makes a cycle impossible.",
    evidence={"logs/threaddump.txt": "Found one Java-level deadlock:\n\"pool-1\": waiting to lock Account@2 (held by \"pool-2\"), holds Account@1\n\"pool-2\": waiting to lock Account@1 (held by \"pool-1\"), holds Account@2\n",
              src("Account"): "package com.example;\n\npublic class Account {\n    long getId() { return 0; }\n    void debit(long cents) { }\n    void credit(long cents) { }\n}\n"},
    keep=[("the debit and credit must still happen under both locks", lambda f: any("from . debit ( cents )" in p[2] and "to . credit ( cents )" in p[2]
           for p in re.findall(_SYNC, f.java(_TS).body("transfer"))))])

# ── recursion without a cycle guard ──────────────────────────────────────────
_TW = src("util/TreeWalker")


def _guard(f):
    j = f.java(_TW)
    s = j.s
    if not re.search(r"(?:HashSet|newSetFromMap|LinkedHashSet)\b", s):
        return False
    early = re.search(r"if \( ! (\w+) \. add \( (\w+) \) \) \{? (?:return|continue)", s)
    check = re.search(r"if \( (?:\w+ == null \|\| )?(\w+) \. contains \( (\w+) \) \) \{? (?:return|continue)", s)
    negated = re.search(r"if \( (\w+) \. add \( (\w+) \) \) \{ (?:.*?)children", s)
    return bool(early or negated or (check and f"{check.group(1)} . add ( {check.group(2)} )" in s))


lab("java-stack-overflow-recursion", "StackOverflowError From Unbounded Recursion",
    "Counting a tree throws StackOverflowError when bad input links a node back to an ancestor. Visit each node at most once, "
    "and count a null node as zero. A bigger thread stack is not a fix.",
    {_TW: """package com.example.util;

import java.util.Set;

public class TreeWalker {
    public int count(Node node) {
        int total = 1;
        for (Node child : node.children()) {
            total += count(child);
        }
        return total;
    }
}
"""},
    {_TW: """package com.example.util;

import java.util.HashSet;
import java.util.Set;

public class TreeWalker {
    public int count(Node node) {
        return count(node, new HashSet<>());
    }

    private int count(Node node, Set<Node> seen) {
        if (node == null || !seen.add(node)) {
            return 0;
        }
        int total = 1;
        for (Node child : node.children()) {
            total += count(child, seen);
        }
        return total;
    }
}
"""},
    [("A node that was already visited is not visited again", _TW,
      lambda f: _guard(f) or f.java(_TW).has(r"if \( node == null \|\| ! \w+ \. add \( node \) \) \{? (?:return|continue)"),
      "carry a Set of visited nodes through the walk", "add a private overload with a Set<Node> seen (a new HashSet<>()) and return 0 when !seen.add(node)"),
     ("A null node counts as zero", _TW, lambda f: f.java(_TW).has(r"(?:node|child|current) == null") or f.java(_TW).has(r"(?:node|child|current) != null"),
      "the first line of the walk", "test node == null before calling node.children()")],
    "Recursion over a graph needs a record of what was already visited, otherwise a cycle never ends.",
    evidence={"logs/app.log": "java.lang.StackOverflowError\n  at com.example.util.TreeWalker.count(TreeWalker.java:9)\n  at com.example.util.TreeWalker.count(TreeWalker.java:9)\n  ... 1024 more\n"},
    keep=[("count(Node) must still walk the children", lambda f: f.java(_TW).has(r"public int count \( Node \w+ \)") and f.java(_TW).has(r"children \( \)"))])

# ── JDBC leak ────────────────────────────────────────────────────────────────
_DAO = src("repo/ReportDao")


def _closes(f, method):
    body = f.java(_DAO).body(method)
    for kind, call in (("Connection", "getConnection"), ("PreparedStatement", "prepareStatement"), ("ResultSet", "executeQuery")):
        m = re.search(rf"(?:{kind}|var) (\w+) = [^;{{}}]*?{call} \(", body)
        if not m:
            return False
        name = m.group(1)
        heads = []
        for t in re.finditer(r"try \(", body):
            depth, i = 1, t.end()
            while depth and i < len(body):
                depth += (body[i] == "(") - (body[i] == ")")
                i += 1
            heads.append(body[t.end():i])
        in_try = any(re.search(rf"(?:{kind}|var) {name} =", h) for h in heads)
        in_finally = re.search(rf"finally \{{.*\b{name} \. close \( \)", body)
        if not (in_try or in_finally):
            return False
    return True


_DAO_BAD = """package com.example.repo;

import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import javax.sql.DataSource;

public class ReportDao {
    private final DataSource dataSource;

    public ReportDao(DataSource dataSource) {
        this.dataSource = dataSource;
    }

    public int countByOwner(String owner) throws Exception {
        Connection con = dataSource.getConnection();
        PreparedStatement ps = con.prepareStatement("select count(*) from report where owner = ?");
        ps.setString(1, owner);
        ResultSet rs = ps.executeQuery();
        rs.next();
        int n = rs.getInt(1);
        con.close();
        return n;
    }

    public String latestTitle(String owner) throws Exception {
        Connection con = dataSource.getConnection();
        PreparedStatement ps = con.prepareStatement("select title from report where owner = ? order by id desc");
        ps.setString(1, owner);
        ResultSet rs = ps.executeQuery();
        String title = rs.next() ? rs.getString(1) : null;
        con.close();
        return title;
    }
}
"""


_DAO_GOOD = _DAO_BAD.split("    public int countByOwner")[0] + """    public int countByOwner(String owner) throws Exception {
        try (Connection con = dataSource.getConnection();
             PreparedStatement ps = con.prepareStatement("select count(*) from report where owner = ?")) {
            ps.setString(1, owner);
            try (ResultSet rs = ps.executeQuery()) {
                rs.next();
                return rs.getInt(1);
            }
        }
    }

    public String latestTitle(String owner) throws Exception {
        try (Connection con = dataSource.getConnection();
             PreparedStatement ps = con.prepareStatement("select title from report where owner = ? order by id desc")) {
            ps.setString(1, owner);
            try (ResultSet rs = ps.executeQuery()) {
                return rs.next() ? rs.getString(1) : null;
            }
        }
    }
}
"""

lab("java-jdbc-pool-leak", "JDBC Connection Leak Exhausts the Pool",
    "The pool empties after a burst of failing queries: ReportDao closes resources only on the success path. Close connection, "
    "statement and result set on every path in both methods, and turn on Hikari leak detection (2 to 60 seconds).",
    {_DAO: _DAO_BAD, YML: "spring:\n  datasource:\n    url: jdbc:postgresql://db:5432/reports\n    hikari:\n      maximum-pool-size: 10\n"},
    {_DAO: _DAO_GOOD, YML: [("maximum-pool-size: 10\n", "maximum-pool-size: 10\n      leak-detection-threshold: 10000\n")]},
    [("countByOwner releases all three JDBC resources on every path", _DAO, lambda f: _closes(f, "countByOwner"),
      "what happens to con when executeQuery throws", "use try-with-resources for the Connection, PreparedStatement and ResultSet"),
     ("latestTitle releases all three JDBC resources on every path", _DAO, lambda f: _closes(f, "latestTitle"),
      "the second method has the same pattern", "use try-with-resources there too"),
     ("Hikari reports connections held too long", YML, lambda f: 2000 <= num(yml_value(f, "spring.datasource.hikari.leakdetectionthreshold")) <= 60000,
      "spring.datasource.hikari.leak-detection-threshold, in milliseconds", "add leak-detection-threshold: 10000")],
    "try-with-resources closes in reverse order on both normal and exceptional exit.",
    evidence={"logs/app.log": "org.postgresql.util.PSQLException: ERROR: canceling statement due to statement timeout\n...\nHikariPool-1 - Connection is not available, request timed out after 30000ms (total=10, active=10, idle=0)\n"},
    keep=[("queries must stay parameterised and the pool size unchanged", lambda f: len(f.java(_DAO).all(r"setString \( 1 , owner \)")) == 2
           and len(f.java(_DAO).all(r"owner = \?")) == 2 and yml_value(f, "spring.datasource.hikari.maximumpoolsize") == 10)])

# ── Redis pool ───────────────────────────────────────────────────────────────
_RS = src("cache/SessionStore")


def _borrowed(f):
    j = f.java(_RS)
    calls = len(j.all(r"getResource \( \)"))
    return calls >= 2 and len(j.all(r"try \( (?:final )?(?:Jedis|var) \w+ = (?:this \. )?pool \. getResource \( \)")) == calls


lab("redis-jedis-connection", "Jedis Pool Exhausted — Could Not Get a Connection",
    "Under load: 'Could not get a resource from the pool'. The pool allows 2 connections and SessionStore never returns them. "
    "Return every connection, size the pool 16 to 128, and make callers wait no longer than 500 ms to 5 s.",
    {YML: "spring:\n  data:\n    redis:\n      host: redis.prod.internal\n      jedis:\n        pool:\n          max-active: 2\n          max-wait: -1ms\n",
     _RS: """package com.example.cache;

import redis.clients.jedis.Jedis;
import redis.clients.jedis.JedisPool;

public class SessionStore {
    private final JedisPool pool;

    public SessionStore(JedisPool pool) {
        this.pool = pool;
    }

    public String load(String id) {
        Jedis jedis = pool.getResource();
        return jedis.get("session:" + id);
    }

    public void save(String id, String value) {
        Jedis jedis = pool.getResource();
        jedis.setex("session:" + id, 1800, value);
    }
}
"""},
    {YML: [("max-active: 2", "max-active: 32"), ("max-wait: -1ms", "max-wait: 2s")],
     _RS: [("        Jedis jedis = pool.getResource();\n        return jedis.get(\"session:\" + id);\n",
            "        try (Jedis jedis = pool.getResource()) {\n            return jedis.get(\"session:\" + id);\n        }\n"),
           ("        Jedis jedis = pool.getResource();\n        jedis.setex(\"session:\" + id, 1800, value);\n",
            "        try (Jedis jedis = pool.getResource()) {\n            jedis.setex(\"session:\" + id, 1800, value);\n        }\n")]},
    [("Every borrowed connection is returned to the pool", _RS, _borrowed, "Jedis is AutoCloseable; close() returns it",
      "wrap each pool.getResource() in try (Jedis jedis = pool.getResource()) { ... }"),
     ("The pool allows 16 to 128 connections", YML, lambda f: 16 <= num(yml_value(f, "spring.data.redis.jedis.pool.maxactive")) <= 128,
      "max-active", "set max-active: 32"),
     ("Waiting for a connection is limited to 500 ms - 5 s", YML, lambda f: str(yml_value(f, "spring.data.redis.jedis.pool.maxwait")) in ("500ms", "1s", "2s", "3s", "4s", "5s", "1000ms", "2000ms", "3000ms", "5000ms"),
      "max-wait; -1 means wait forever", "set max-wait: 2s")],
    "A borrowed connection that is never closed is gone from the pool; a bigger pool only delays exhaustion.",
    evidence={"logs/app.log": "redis.clients.jedis.exceptions.JedisExhaustedPoolException: Could not get a resource from the pool\n  at com.example.cache.SessionStore.load(SessionStore.java:14)\n"},
    keep=[("sessions are still read and written with their TTL", lambda f: f.java(_RS).has(r'jedis \. get \( "session:" \+ id \)')
           and f.java(_RS).has(r'jedis \. setex \( "session:" \+ id , 1800 , value \)') and yml_value(f, "spring.data.redis.host") == "redis.prod.internal")])

# ── flaky test ───────────────────────────────────────────────────────────────
_TEST = "src/test/java/com/example/OrderServiceTest.java"


def _isolated(f):
    j = f.java(_TEST)
    if not j.has(r"static (?:final )?OrderService \w+"):
        return j.has(r"OrderService")
    return j.has(r"@ BeforeEach (?:public )?void \w+ \( \) \{[^}]*\bservice = new OrderService")


def _waits(f):
    j = f.java(_TEST)
    calls = len(j.all(r"submitAsync \("))
    direct = len(j.all(r'submitAsync \( "[^"]*" \) \. (?:join|get) \('))
    stored = len([v for v in j.all(r'(\w+) = service \. submitAsync \( "[^"]*" \) ;') if j.has(rf"\b{v} \. (?:join|get) \(")])
    awaited = len(j.all(r"await \( \) \..*?until"))
    return calls >= 1 and not j.has(r"sleep \(") and max(direct + stored, awaited) >= calls


lab("junit-flaky-test", "Flaky JUnit Test Failing Intermittently in CI",
    "OrderServiceTest fails now and then in CI. The tests share one service instance, so order matters, and one test sleeps "
    "50 ms and hopes the asynchronous submit has finished. Give each test its own service and wait on the returned future.",
    {_TEST: """package com.example;

import static org.junit.jupiter.api.Assertions.assertEquals;

import org.junit.jupiter.api.Test;

class OrderServiceTest {
    static OrderService service = new OrderService();

    @Test
    void recordsSubmittedOrder() throws Exception {
        service.submitAsync("A-1");
        Thread.sleep(50);
        assertEquals(1, service.count());
    }

    @Test
    void startsEmpty() {
        assertEquals(0, service.count());
    }
}
"""},
    {_TEST: [("    static OrderService service = new OrderService();", "    private final OrderService service = new OrderService();"),
             ("        service.submitAsync(\"A-1\");\n        Thread.sleep(50);\n", "        service.submitAsync(\"A-1\").join();\n")]},
    [("Each test gets a fresh service", _TEST, _isolated, "the static field; JUnit 5 creates a new test instance per method",
      "make the field an instance field (private final OrderService service = new OrderService();) or build it in @BeforeEach"),
     ("The test waits for the asynchronous work instead of sleeping", _TEST, _waits, "submitAsync returns a CompletableFuture<Void>",
      "replace the submit and Thread.sleep(50) with service.submitAsync(\"A-1\").join();")],
    "Tests must not share mutable state or rely on timing.",
    evidence={"logs/ci.log": "run 41  PASS\nrun 42  FAIL recordsSubmittedOrder: expected: <1> but was: <0>\nrun 43  FAIL startsEmpty: expected: <0> but was: <1>\n",
              src("OrderService"): "package com.example;\n\nimport java.util.concurrent.CompletableFuture;\n\npublic class OrderService {\n    public CompletableFuture<Void> submitAsync(String id) { return null; }\n    public int count() { return 0; }\n}\n"},
    keep=[("both tests and their assertions stay enabled", lambda f: len(f.java(_TEST).all(r"@ Test\b")) == 2 and not f.java(_TEST).has("Disabled")
           and f.java(_TEST).has(r"assertEquals \( 1 , service \. count \( \) \)") and f.java(_TEST).has(r"assertEquals \( 0 , service \. count \( \) \)"))])

# ── lazy loading outside the session ─────────────────────────────────────────
_OS, _OR, _ORDER = src("order/OrderService"), src("order/OrderRepository"), src("order/Order")


def _fetches(f):
    r, s = f.java(_OR), f.java(_OS)
    header = r.s
    graph = re.search(r'@ EntityGraph \( attributePaths = (?:\{ )?"items"(?: \})? \) (?:(?!;).)*\b(\w+) \(', header)
    query = re.search(r'@ Query \( "[^"]*join fetch \w+\.items[^"]*" \) (?:(?!;).)*\b(\w+) \(', header)
    for hit, fq in ((graph, "org.springframework.data.jpa.repository.EntityGraph"), (query, "org.springframework.data.jpa.repository.Query")):
        if hit and r.imports(fq) and re.search(rf"orders \. {hit.group(1)} \(", s.body("find")):
            return True
    return bool(re.search(r"Hibernate \. initialize \( \w+ \. getItems \( \) \)|\. getItems \( \) \. size \( \)", s.body("find")))


lab("java-hibernate-lazy-init-exception", "LazyInitializationException Outside the Session",
    "GET /orders/{id} fails with LazyInitializationException when the controller reads order.getItems(). Load the items inside "
    "a read-only transaction in OrderService.find. Turning open-in-view back on, or making the relation eager, is not allowed.",
    {_OS: """package com.example.order;

import org.springframework.stereotype.Service;

@Service
public class OrderService {
    private final OrderRepository orders;

    public OrderService(OrderRepository orders) {
        this.orders = orders;
    }

    public Order find(Long id) {
        return orders.findById(id).orElseThrow();
    }
}
""", _OR: """package com.example.order;

import org.springframework.data.jpa.repository.JpaRepository;

public interface OrderRepository extends JpaRepository<Order, Long> {
}
"""},
    {_OS: [("import org.springframework.stereotype.Service;\n", "import org.springframework.stereotype.Service;\nimport org.springframework.transaction.annotation.Transactional;\n"),
           ("    public Order find(Long id) {\n        return orders.findById(id)", "    @Transactional(readOnly = true)\n    public Order find(Long id) {\n        return orders.findWithItems(id)")],
     _OR: """package com.example.order;

import java.util.Optional;
import org.springframework.data.jpa.repository.EntityGraph;
import org.springframework.data.jpa.repository.JpaRepository;

public interface OrderRepository extends JpaRepository<Order, Long> {
    @EntityGraph(attributePaths = "items")
    Optional<Order> findWithItemsById(Long id);

    default Optional<Order> findWithItems(Long id) {
        return findWithItemsById(id);
    }
}
"""},
    [("find() loads the items before returning", _OS, lambda f: _fetches(f) or (f.java(_OS).has(r"orders \. findWithItems \(") and f.java(_OR).has(r'@ EntityGraph \( attributePaths = "items" \)') and f.java(_OR).imports("org.springframework.data.jpa.repository.EntityGraph")),
      "a repository method with @EntityGraph or a join fetch query, or initialising the collection inside the service",
      "annotate a repository finder with @EntityGraph(attributePaths = \"items\") (or join fetch) and call it from find()"),
     ("find() runs in a read-only transaction", _OS, lambda f: f.java(_OS).has(r"@ Transactional \( readOnly = true \) public Order find")
      and f.java(_OS).imports("org.springframework.transaction.annotation.Transactional"),
      "Spring's @Transactional and its import", "add @Transactional(readOnly = true) to find() with its import")],
    "A lazy collection can only be read while the persistence session that loaded its owner is open.",
    evidence={"logs/app.log": "org.hibernate.LazyInitializationException: failed to lazily initialize a collection of role: com.example.order.Order.items: could not initialize proxy - no Session\n",
              _ORDER: "package com.example.order;\n\n@Entity\npublic class Order {\n    @Id private Long id;\n    @OneToMany(mappedBy = \"order\")\n    private List<Item> items;\n}\n",
              YML: "spring:\n  jpa:\n    open-in-view: false\n"},
    keep=[("find(Long) must still return the Order", lambda f: f.java(_OS).has(r"public Order find \( Long id \)"))])

# ── JPA N+1 ──────────────────────────────────────────────────────────────────


def _one_query(f):
    j = f.java(_OR)
    graph = j.has(r'@ EntityGraph \( attributePaths = (?:\{ )?"lines"(?: \})? \) (?:(?!;).)*\bfindByCustomerId \(') and j.imports("org.springframework.data.jpa.repository.EntityGraph")
    query = j.has(r'@ Query \( "[^"]*join fetch \w+\.lines[^"]*:customerId[^"]*" \) (?:(?!;).)*\bfindByCustomerId \(') and j.imports("org.springframework.data.jpa.repository.Query")
    return graph or query


lab("jpa-n-plus-1", "JPA N+1 Query Storm Hammering the Database",
    "Listing a customer's 200 orders runs 201 queries. Load the order lines with the orders in findByCustomerId, set a batch "
    "fetch size (10 to 100) as a safety net for other lazy paths, and log SQL at debug so the query count can be seen.",
    {_OR: """package com.example.order;

import java.util.List;
import org.springframework.data.jpa.repository.JpaRepository;

public interface OrderRepository extends JpaRepository<Order, Long> {
    List<Order> findByCustomerId(Long customerId);
}
""", YML: "spring:\n  jpa:\n    open-in-view: false\n"},
    {_OR: [("import org.springframework.data.jpa.repository.JpaRepository;\n", "import org.springframework.data.jpa.repository.EntityGraph;\nimport org.springframework.data.jpa.repository.JpaRepository;\n"),
           ("    List<Order> findByCustomerId", "    @EntityGraph(attributePaths = \"lines\")\n    List<Order> findByCustomerId")],
     YML: [("    open-in-view: false\n", "    open-in-view: false\n    properties:\n      hibernate:\n        default_batch_fetch_size: 50\nlogging:\n  level:\n    org.hibernate.SQL: debug\n")]},
    [("findByCustomerId fetches the lines together with the orders", _OR, _one_query, "@EntityGraph or a join fetch @Query on that method",
      "add @EntityGraph(attributePaths = \"lines\") above findByCustomerId, with its import"),
     ("Other lazy associations are fetched in batches of 10 to 100", YML, lambda f: 10 <= num(yml_value(f, "spring.jpa.properties.hibernate.defaultbatchfetchsize")) <= 100,
      "spring.jpa.properties.hibernate.default_batch_fetch_size", "add default_batch_fetch_size: 50"),
     ("SQL statements are logged at debug", YML, lambda f: str(yml_value(f, "logging.level.org.hibernate.sql")).lower() == "debug",
      "logging.level for org.hibernate.SQL", "add logging.level.org.hibernate.SQL: debug")],
    "Loading a collection per parent row is the N+1 pattern. Fetch it in the parent query.",
    evidence={"logs/sql.log": "select o.* from orders o where o.customer_id=?\nselect l.* from order_line l where l.order_id=?\nselect l.* from order_line l where l.order_id=?\n... 198 more\n",
              _ORDER: "package com.example.order;\n\n@Entity\npublic class Order {\n    @Id private Long id;\n    private Long customerId;\n    @OneToMany(mappedBy = \"order\")\n    private List<OrderLine> lines;\n}\n"},
    keep=[("open-in-view stays off and the finder keeps its signature", lambda f: yml_value(f, "spring.jpa.openinview") is False
           and f.java(_OR).has(r"List < Order > findByCustomerId \( Long customerId \)"))])

# ── Jackson recursion ────────────────────────────────────────────────────────
_JO, _JL = src("model/Order"), src("model/LineItem")


def _ann(j, ann, field):
    return j.has(rf"@ {ann}\b(?: \([^)]*\))? (?:@ \w+(?: \([^)]*\))? )*private [^;=]*\b{field} ;") and j.imports(f"com.fasterxml.jackson.annotation.{ann}")


def _no_loop(f):
    o, ln = f.java(_JO), f.java(_JL)
    managed = _ann(o, "JsonManagedReference", "items") and _ann(ln, "JsonBackReference", "order")
    ignored = _ann(ln, "JsonIgnore", "order")
    props = o.has(r'@ JsonIgnoreProperties \( (?:value = )?(?:\{ )?"order"(?: \})? \) (?:@ \w+ )*private [^;]*\bitems ;') and o.imports("com.fasterxml.jackson.annotation.JsonIgnoreProperties")
    identity = all(x.has(r"@ JsonIdentityInfo \(") and x.imports("com.fasterxml.jackson.annotation.JsonIdentityInfo") for x in (o, ln))
    return managed or ignored or props or identity


lab("java-jackson-serialization-loop", "Jackson Infinite Recursion on a Bidirectional Relationship",
    "Serialising an Order recurses Order -> LineItem -> Order until the stack overflows. Stop the loop while the response still "
    "contains the items, and never expose the internal costPrice of a line item.",
    {_JO: """package com.example.model;

import java.util.List;

public class Order {
    private String id;
    private List<LineItem> items;

    public String getId() { return id; }
    public List<LineItem> getItems() { return items; }
}
""", _JL: """package com.example.model;

public class LineItem {
    private String sku;
    private long costPrice;
    private Order order;

    public String getSku() { return sku; }
    public long getCostPrice() { return costPrice; }
    public Order getOrder() { return order; }
}
"""},
    {_JL: [("package com.example.model;\n\n", "package com.example.model;\n\nimport com.fasterxml.jackson.annotation.JsonIgnore;\n\n"),
           ("    private long costPrice;\n    private Order order;", "    @JsonIgnore\n    private long costPrice;\n    @JsonIgnore\n    private Order order;")]},
    [("Serialising an Order with its items terminates", _JL, _no_loop, "the back reference from LineItem to Order",
      "add @JsonIgnore (with its import) to LineItem.order, or pair @JsonManagedReference and @JsonBackReference"),
     ("costPrice is never serialised", _JL, lambda f: _ann(f.java(_JL), "JsonIgnore", "costPrice"), "the field that must stay internal",
      "add @JsonIgnore to the costPrice field")],
    "Jackson follows every getter. One side of a bidirectional link must be left out of the output.",
    evidence={"logs/app.log": "com.fasterxml.jackson.databind.JsonMappingException: Document nesting depth exceeds the maximum (through reference chain: Order[\"items\"]->LineItem[\"order\"]->Order[\"items\"]->...)\n"},
    keep=[("the items and SKU must still be part of the response", lambda f: f.java(_JO).has("getItems") and f.java(_JL).has("getSku")
           and not _ann(f.java(_JO), "JsonIgnore", "items") and not _ann(f.java(_JL), "JsonIgnore", "sku"))])

# ── circular beans ───────────────────────────────────────────────────────────
_BC, _NS = src("config/BeanConfig"), src("service/NotificationService")


def _acyclic(f):
    j = f.java(_BC)
    beans = {}
    for name, (header, _) in j.methods().items():
        if "@ Bean" in header:
            m = re.search(rf"(\w+) {name} \((.*)\)", header)
            beans[m.group(1)] = re.findall(r"(\w+) \w+(?: ,|$)", m.group(2).strip())
    if not {"OrderService", "NotificationService"} <= set(beans):
        return False

    def cyclic(node, seen):
        return node in seen or any(cyclic(d, seen | {node}) for d in beans.get(node, ()))

    return not any(cyclic(n, frozenset()) for n in beans)


lab("java-spring-circular-dependency", "Spring Circular Bean Dependency Aborts Startup",
    "Startup aborts with a cycle between orderService and notificationService. NotificationService only calls find(), which "
    "OrderService merely forwards to OrderRepository. Depend on the repository instead. @Lazy and allow-circular-references are not acceptable.",
    {_BC: """package com.example.config;

@Configuration
public class BeanConfig {
    @Bean
    public OrderRepository orderRepository() {
        return new OrderRepository();
    }

    @Bean
    public OrderService orderService(OrderRepository repository, NotificationService notifications) {
        return new OrderService(repository, notifications);
    }

    @Bean
    public NotificationService notificationService(OrderService orders) {
        return new NotificationService(orders);
    }
}
""", _NS: """package com.example.service;

public class NotificationService {
    private final OrderService orders;

    public NotificationService(OrderService orders) {
        this.orders = orders;
    }

    public void shipped(String id) {
        send(orders.find(id).email());
    }

    private void send(String email) {
    }
}
"""},
    {_BC: [("notificationService(OrderService orders) {\n        return new NotificationService(orders);", "notificationService(OrderRepository repository) {\n        return new NotificationService(repository);")],
     _NS: [("    private final OrderService orders;", "    private final OrderRepository orders;"), ("public NotificationService(OrderService orders)", "public NotificationService(OrderRepository orders)")]},
    [("The bean definitions contain no dependency cycle", _BC, _acyclic, "the parameters of the two @Bean methods",
      "give notificationService an OrderRepository parameter and pass it to the constructor"),
     ("NotificationService no longer depends on OrderService", _NS, lambda f: not f.java(_NS).has(r"\bOrderService\b") and f.java(_NS).has(r"NotificationService \( OrderRepository \w+ \)"),
      "its field and constructor type", "change the field and constructor parameter to OrderRepository")],
    "A constructor cycle means responsibilities are tangled. Depend on the smaller collaborator that has what is needed.",
    evidence={"logs/startup.log": "The dependencies of some of the beans in the application context form a cycle:\n┌─────┐\n|  orderService\n↑     ↓\n|  notificationService\n└─────┘\n",
              src("repo/OrderRepository"): "package com.example.repo;\n\npublic class OrderRepository {\n    public Order find(String id) { return null; }\n}\n"},
    keep=[("shipped() must still look the order up and send, without @Lazy", lambda f: f.java(_NS).has(r"send \( orders \. find \( id \) \. email \( \) \)")
           and not f.java(_BC).has("Lazy") and f.java(_BC).has("new NotificationService") and f.java(_BC).has("new OrderService"))])

# ── duplicate bean names ─────────────────────────────────────────────────────
_PAY, _FAKE, _CHK = src("config/PaymentConfig"), src("config/LegacyConfig"), src("service/CheckoutService")


def _beans(f):
    out = []
    for path in (_PAY, _FAKE):
        if path not in f:
            continue
        for name, (header, body) in f.java(path).methods().items():
            if "@ Bean" in header and "PaymentClient " in header:
                m = re.search(r'@ Bean \( (?:name = )?"(\w+)"', header)
                out.append((m.group(1) if m else name, "@ Primary" in header, body))
    return out


def _unambiguous(f):
    beans = _beans(f)
    names = [b[0] for b in beans]
    if not beans or len(set(names)) != len(names):
        return False
    q = re.search(r'@ Qualifier \( "(\w+)" \)', f.java(_CHK).s)
    real = [b[0] for b in beans if "pay.prod.internal" in b[2]]
    if len(beans) == 1:
        return bool(real) and (not q or q.group(1) in names)
    if q:
        return q.group(1) in real
    return [b[0] for b in beans if b[1]] == real


lab("java-spring-bean-override-conflict", "Duplicate Bean Definition — Overriding Disabled",
    "Startup fails: two configuration classes both define a bean called paymentClient. CheckoutService must get the real "
    "gateway (pay.prod.internal). Do not allow bean overriding.",
    {_PAY: """package com.example.config;

@Configuration
public class PaymentConfig {
    @Bean
    public PaymentClient paymentClient() {
        return new PaymentClient("https://pay.prod.internal");
    }
}
""", _FAKE: """package com.example.config;

@Configuration
public class LegacyConfig {
    @Bean
    public PaymentClient paymentClient() {
        return new PaymentClient("http://pay-legacy.internal");
    }
}
"""},
    {_FAKE: [("public PaymentClient paymentClient()", "public PaymentClient legacyPaymentClient()")],
     _PAY: [("    @Bean\n", "    @Bean\n    @Primary\n")]},
    [("No two beans share a name", _PAY, lambda f: _beans(f) and len({b[0] for b in _beans(f)}) == len(_beans(f)), "the @Bean method names in both classes",
      "rename LegacyConfig's bean method to legacyPaymentClient (or delete that bean)"),
     ("CheckoutService unambiguously receives the real gateway", _PAY, _unambiguous, "which bean wins when two share a type: @Primary or @Qualifier",
      "add @Primary to PaymentConfig.paymentClient()")],
    "Two beans of one type are fine when their names differ and the injection point can tell which it wants.",
    evidence={"logs/startup.log": "The bean 'paymentClient', defined in class path resource [com/example/config/PaymentConfig.class], could not be registered. A bean with that name has already been defined in [com/example/config/LegacyConfig.class] and overriding is disabled.\n",
              _CHK: "package com.example.service;\n\n@Service\npublic class CheckoutService {\n    CheckoutService(PaymentClient client) {\n    }\n}\n",
              YML: "spring:\n  main:\n    allow-bean-definition-overriding: false\n"},
    keep=[("the real gateway bean must remain", lambda f: f.java(_PAY).has(r'new PaymentClient \( "https://pay.prod.internal" \)'))])

# ── scheduled job ────────────────────────────────────────────────────────────
_JOB, _MAIN = src("jobs/CleanupJob"), src("Application")


def _enabled(f):
    j = f.java(_MAIN)
    return j.has(r"@ EnableScheduling\b") and j.imports("org.springframework.scheduling.annotation.EnableScheduling")


def _cron(f):
    m = re.search(r'@ Scheduled \( cron = "([^"]*)" \)', f.java(_JOB).s)
    return bool(m) and m.group(1).split() in (["0", "*/5", "*", "*", "*", "*"], ["0", "0/5", "*", "*", "*", "*"], ["0", "*/5", "*", "*", "*", "?"], ["0", "0/5", "*", "*", "*", "?"])


lab("java-spring-scheduler-not-running", "Scheduled Job Never Fires (@Scheduled Not Enabled)",
    "The cleanup job should run every 5 minutes and never runs. Enable scheduling in the application and give the job a valid "
    "Spring cron expression (Spring uses six fields, seconds first).",
    {_MAIN: """package com.example;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {
    public static void main(String[] args) {
        SpringApplication.run(Application.class, args);
    }
}
""", _JOB: """package com.example.jobs;

import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Component
public class CleanupJob {
    @Scheduled(cron = "*/5 * * * *")
    public void cleanup() {
        purgeExpiredSessions();
    }

    private void purgeExpiredSessions() {
    }
}
"""},
    {_MAIN: [("import org.springframework.boot.autoconfigure.SpringBootApplication;\n", "import org.springframework.boot.autoconfigure.SpringBootApplication;\nimport org.springframework.scheduling.annotation.EnableScheduling;\n"),
             ("@SpringBootApplication\n", "@SpringBootApplication\n@EnableScheduling\n")],
     _JOB: [('"*/5 * * * *"', '"0 */5 * * * *"')]},
    [("Scheduling is enabled", _MAIN, _enabled, "@Scheduled does nothing without an enabling annotation on a configuration class",
      "add @EnableScheduling (with its import) to Application"),
     ("The cron expression fires every five minutes", _JOB, _cron, "the number of fields in the cron string", "use cron = \"0 */5 * * * *\"")],
    "Spring ignores @Scheduled until scheduling is enabled, and its cron format starts with a seconds field.",
    evidence={"logs/app.log": "Started Application in 3.1 seconds\n(no CleanupJob output in the last 24 h)\n"},
    keep=[("the job stays a component that purges sessions", lambda f: f.java(_JOB).has(r"@ Component\b") and "purgeExpiredSessions ( )" in f.java(_JOB).body("cleanup")
           and f.java(_MAIN).has(r"SpringApplication \. run"))])

# ── CORS ─────────────────────────────────────────────────────────────────────
_WEB = src("config/WebConfig")


def _args(f, call):
    m = re.search(rf"\. {call} \( ([^)]*) \)", f.java(_WEB).s)
    return re.findall(r'"([^"]*)"', m.group(1)) if m else []


lab("java-spring-cors-misconfigured", "CORS Misconfiguration Blocks the Frontend",
    "The browser blocks calls from https://shop.example.com to the API. It sends GET, POST, PUT and DELETE with cookies and "
    "the Authorization and Content-Type headers. Allow exactly that origin (localhost:3000 may stay); a wildcard origin is not allowed.",
    {_WEB: """package com.example.config;

@Configuration
public class WebConfig implements WebMvcConfigurer {
    @Override
    public void addCorsMappings(CorsRegistry registry) {
        registry.addMapping("/api/**")
                .allowedOrigins("http://localhost:3000")
                .allowedMethods("GET", "POST")
                .allowedHeaders("Content-Type");
    }
}
"""},
    {_WEB: [('.allowedOrigins("http://localhost:3000")', '.allowedOrigins("https://shop.example.com", "http://localhost:3000")'),
            ('.allowedMethods("GET", "POST")', '.allowedMethods("GET", "POST", "PUT", "DELETE")'),
            ('.allowedHeaders("Content-Type");', '.allowedHeaders("Content-Type", "Authorization")\n                .allowCredentials(true);')]},
    [("The shop origin is allowed, without wildcards", _WEB, lambda f: "https://shop.example.com" in _args(f, "allowedOrigins") and not any("*" in o for o in _args(f, "allowedOrigins") + _args(f, "allowedOriginPatterns")),
      "allowedOrigins; the value is scheme, host and port with no trailing slash", "add \"https://shop.example.com\" to allowedOrigins"),
     ("All four methods are allowed", _WEB, lambda f: {"GET", "POST", "PUT", "DELETE"} <= set(_args(f, "allowedMethods")) or _args(f, "allowedMethods") == ["*"],
      "allowedMethods", "allow \"GET\", \"POST\", \"PUT\", \"DELETE\""),
     ("Cookies and the Authorization header are accepted", _WEB,
      lambda f: f.java(_WEB).has(r"\. allowCredentials \( true \)") and ({"Content-Type", "Authorization"} <= set(_args(f, "allowedHeaders")) or _args(f, "allowedHeaders") == ["*"]),
      "allowedHeaders and allowCredentials", "allow the Authorization header and add .allowCredentials(true)")],
    "Credentialed cross-origin requests need an explicit origin, and every method and header used must be listed for the preflight.",
    evidence={"logs/browser-console.txt": "Access to fetch at 'https://api.example.com/api/cart' from origin 'https://shop.example.com' has been blocked by CORS policy: Response to preflight request doesn't pass access control check.\n"},
    keep=[("the mapping stays limited to /api/**", lambda f: f.java(_WEB).has(r'addMapping \( "/api/\*\*" \)') and len(f.java(_WEB).all("addMapping")) == 1)])

# ── transaction rollback ─────────────────────────────────────────────────────
_PS = src("service/PaymentService")


def _rollback(f):
    j = f.java(_PS)
    m = re.search(r"@ Transactional(?: \(([^)]*)\))? public void pay \(", j.s)
    return bool(m) and re.search(r"rollbackFor = (?:\{ )?(?:[\w.]+ \. class , )*(?:PaymentDeclinedException|Exception|Throwable) \. class", m.group(1) or "") is not None


def _proxied(f):
    j = f.java(_PS)
    body = j.body("payAll")
    if re.search(r"(?<!\. )\bpay \( |this \. pay \(", body):
        return False
    m = re.search(r"@ (?:Autowired @ Lazy|Lazy @ Autowired|Autowired|Lazy) private PaymentService (\w+) ;", j.s)
    return bool(m) and re.search(rf"\b{m.group(1)} \. pay \(", body) is not None


lab("java-spring-transaction-rollback", "@Transactional Not Rolling Back on a Checked Exception",
    "A declined payment leaves the ledger debited. pay() throws the checked PaymentDeclinedException, and payAll() calls pay() "
    "on itself, bypassing the transactional proxy. Each payment must run in its own transaction and roll back when declined.",
    {_PS: """package com.example.service;

import java.util.List;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.context.annotation.Lazy;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class PaymentService {
    private final Ledger ledger;
    private final Gateway gateway;

    public PaymentService(Ledger ledger, Gateway gateway) {
        this.ledger = ledger;
        this.gateway = gateway;
    }

    public void payAll(List<Payment> payments) {
        for (Payment payment : payments) {
            try {
                pay(payment);
            } catch (PaymentDeclinedException e) {
                payment.markFailed();
            }
        }
    }

    @Transactional
    public void pay(Payment payment) throws PaymentDeclinedException {
        ledger.debit(payment);
        gateway.charge(payment);
    }
}
"""},
    {_PS: [("    private final Gateway gateway;\n", "    private final Gateway gateway;\n\n    @Autowired\n    @Lazy\n    private PaymentService self;\n"),
           ("                pay(payment);", "                self.pay(payment);"),
           ("    @Transactional\n", "    @Transactional(rollbackFor = PaymentDeclinedException.class)\n")]},
    [("pay() rolls back when the checked exception is thrown", _PS, _rollback, "@Transactional rolls back only unchecked exceptions by default",
      "use @Transactional(rollbackFor = PaymentDeclinedException.class) on pay()"),
     ("payAll() calls pay() through the Spring proxy", _PS, _proxied, "a call to this.pay() never passes through the proxy",
      "inject the bean into itself (@Autowired @Lazy private PaymentService self;) and call self.pay(payment)")],
    "Transaction advice lives in a proxy around the bean, and by default ignores checked exceptions.",
    evidence={"logs/app.log": "PaymentDeclinedException: card declined (payment p-771)\nledger row for p-771 is still present after the request\n"},
    keep=[("each payment still debits, charges and is marked failed on decline", lambda f: "ledger . debit ( payment ) ; gateway . charge ( payment )" in f.java(_PS).body("pay")
           and "payment . markFailed ( )" in f.java(_PS).body("payAll"))])

# ── actuator exposure ────────────────────────────────────────────────────────
_SC = src("config/SecurityConfig")


def _exposed(f):
    inc = f.yml(YML).get("management.endpoints.web.exposure.include")
    got = set(inc if isinstance(inc, list) else str(inc).replace(" ", "").split(","))
    return {"health", "prometheus"} <= got <= {"health", "info", "prometheus"}


def _locked(f):
    s = f.java(_SC).s
    if re.search(r'"/actuator/\*\*" \) \. permitAll', s):
        return False
    rule = re.search(r'(?:requestMatchers \( "/actuator/\*\*" \)|requestMatchers \( EndpointRequest \. toAnyEndpoint \( \) \)) \. (?:hasRole|hasAuthority|hasAnyRole) \( "\w+"', s)
    health = re.search(r'"/actuator/health(?:/\*\*)?"(?: , "[^"]*")* \) \. permitAll', s)
    return bool(rule and health and health.start() < rule.start())


lab("java-spring-actuator-exposed", "Actuator Endpoints Exposed Without Auth",
    "/actuator/env and /actuator/heapdump are public. Expose only health, info and prometheus, hide health details from "
    "anonymous callers, and require the OPS role for actuator paths other than the health check the load balancer uses.",
    {YML: 'management:\n  endpoints:\n    web:\n      exposure:\n        include: "*"\n  endpoint:\n    health:\n      show-details: always\n',
     _SC: """package com.example.config;

@Configuration
public class SecurityConfig {
    @Bean
    SecurityFilterChain chain(HttpSecurity http) throws Exception {
        http.authorizeHttpRequests(auth -> auth
                .requestMatchers("/actuator/**").permitAll()
                .anyRequest().authenticated());
        return http.build();
    }
}
"""},
    {YML: [('include: "*"', "include: health,info,prometheus"), ("show-details: always", "show-details: when-authorized")],
     _SC: [('.requestMatchers("/actuator/**").permitAll()', '.requestMatchers("/actuator/health").permitAll()\n                .requestMatchers("/actuator/**").hasRole("OPS")')]},
    [("Only health, info and prometheus are exposed", YML, _exposed, "management.endpoints.web.exposure.include", "set include: health,info,prometheus"),
     ("Health details are not shown to anonymous callers", YML, lambda f: f.yml(YML).get("management.endpoint.health.showdetails") in ("never", "when-authorized"),
      "management.endpoint.health.show-details", "set show-details: when-authorized"),
     ("Actuator paths need the OPS role, except the health check", _SC, _locked, "the order of the request matchers: the first match wins",
      "permit /actuator/health, then .requestMatchers(\"/actuator/**\").hasRole(\"OPS\")")],
    "Management endpoints reveal configuration and memory. Expose few, and protect them.",
    evidence={"logs/access.log": "203.0.113.50 GET /actuator/env 200\n203.0.113.50 GET /actuator/heapdump 200 512MB\n"},
    keep=[("other requests still need authentication", lambda f: f.java(_SC).has(r"anyRequest \( \) \. authenticated \( \)"))])

# ── starvation on a synchronized cache ───────────────────────────────────────
_CM = src("CacheManager")


def _unlocked(f):
    """The loader is used, and never from inside a synchronized method or block."""
    j = f.java(_CM)
    loads = r"loader (?:\. load \(|:: load\b)|computeIfAbsent"
    if not j.has(r"loader (?:\. load \(|:: load\b)"):
        return False
    if any("synchronized" in head and re.search(loads, body) for head, body in j.methods().values()):
        return False
    for m in re.finditer(r"synchronized \( [^)]* \) \{", j.s):
        depth, i = 1, m.end()
        while depth and i < len(j.s):
            depth += (j.s[i] == "{") - (j.s[i] == "}")
            i += 1
        if re.search(loads, j.s[m.end():i]):
            return False
    return True


lab("thread-deadlock", "Thread Pool Starvation From a Synchronized Bottleneck",
    "All request threads are BLOCKED on CacheManager: one slow refresh (2 s) holds the object lock for every key. Lookups of "
    "other keys must not wait for it, the cache must stay thread-safe, and each missing key must still be loaded only once.",
    {_CM: """package com.example;

import java.util.HashMap;
import java.util.Map;

public class CacheManager {
    private final Map<String, String> cache = new HashMap<>();
    private final Loader loader;

    public CacheManager(Loader loader) {
        this.loader = loader;
    }

    public synchronized String get(String key) {
        String value = cache.get(key);
        if (value == null) {
            value = loader.load(key);
            cache.put(key, value);
        }
        return value;
    }
}
"""},
    {_CM: [("import java.util.HashMap;\nimport java.util.Map;\n", "import java.util.Map;\nimport java.util.concurrent.ConcurrentHashMap;\n"),
           ("new HashMap<>()", "new ConcurrentHashMap<>()"),
           ("    public synchronized String get(String key) {\n        String value = cache.get(key);\n        if (value == null) {\n            value = loader.load(key);\n            cache.put(key, value);\n        }\n        return value;\n",
            "    public String get(String key) {\n        return cache.computeIfAbsent(key, loader::load);\n")]},
    [("No object-wide lock is held while loading", _CM, _unlocked,
      "the synchronized keyword on get()", "remove synchronized and use cache.computeIfAbsent(key, loader::load)"),
     ("The map is safe for concurrent use and loads a key once", _CM,
      lambda f: f.java(_CM).has(r"new ConcurrentHashMap <") and f.java(_CM).imports("java.util.concurrent.ConcurrentHashMap") and f.java(_CM).has(r"cache \. computeIfAbsent \( key ,"),
      "ConcurrentHashMap and its atomic computeIfAbsent", "use a ConcurrentHashMap (import it) and computeIfAbsent")],
    "A method-wide lock serialises unrelated work. ConcurrentHashMap locks only the entry being computed.",
    evidence={"logs/threaddump.txt": "\"http-nio-8080-exec-1\" BLOCKED on com.example.CacheManager@1f owned by \"http-nio-8080-exec-7\"\n... 199 threads BLOCKED on the same monitor\n"},
    keep=[("get(String) must still load missing values through the loader", lambda f: f.java(_CM).has(r"public (?:synchronized )?String get \( String key \)")
           and f.java(_CM).has(r"loader (?:\. load|:: load)"))])

# ── RabbitMQ consumer ────────────────────────────────────────────────────────
_RC, _OL = src("messaging/QueueConfig"), src("messaging/OrderListener")
_SIMPLE = "spring.rabbitmq.listener.simple."


def _acks(f):
    mode = str(f.yml(YML).get(_SIMPLE + "acknowledgemode", "auto")).lower()
    if mode == "auto":
        return not f.java(_OL).has(r"basic(?:Ack|Nack|Reject) \(")
    body = f.java(_OL).body("onOrder")
    return mode == "manual" and "channel . basicAck ( tag , false )" in body and re.search(r"channel \. (?:basicNack \( tag , false , false|basicReject \( tag , false) \)", body) is not None


lab("rabbitmq-consumer-stuck", "RabbitMQ Consumer Stuck — Unacked Messages Pile Up",
    "The orders queue shows thousands of unacked messages: the listener runs with manual acknowledgement and never "
    "acknowledges. Acknowledge processed messages, take at most 10 to 250 at a time, and send failures to the exchange "
    "orders.dlx instead of redelivering them for ever.",
    {YML: "spring:\n  rabbitmq:\n    listener:\n      simple:\n        acknowledge-mode: manual\n",
     _OL: """package com.example.messaging;

@Component
public class OrderListener {
    @RabbitListener(queues = "orders")
    public void onOrder(Order order) {
        process(order);
    }

    private void process(Order order) {
    }
}
""", _RC: """package com.example.messaging;

@Configuration
public class QueueConfig {
    @Bean
    Queue orders() {
        return QueueBuilder.durable("orders").build();
    }
}
"""},
    {YML: [("acknowledge-mode: manual\n", "acknowledge-mode: auto\n        prefetch: 50\n        default-requeue-rejected: false\n")],
     _RC: [('durable("orders").build()', 'durable("orders").deadLetterExchange("orders.dlx").build()')]},
    [("Processed messages are acknowledged", YML, _acks, "who acknowledges: the container (auto) or your code (manual)",
      "set acknowledge-mode: auto"),
     ("The consumer prefetches between 10 and 250 messages", YML, lambda f: 10 <= num(f.yml(YML).get(_SIMPLE + "prefetch")) <= 250,
      "spring.rabbitmq.listener.simple.prefetch", "add prefetch: 50"),
     ("Failed messages go to orders.dlx and are not requeued", _RC,
      lambda f: (f.java(_RC).has(r'\. deadLetterExchange \( "orders.dlx" \)') or f.java(_RC).has(r'\. (?:withArgument|ttl)? ?\( "x-dead-letter-exchange" , "orders.dlx" \)'))
      and (f.yml(YML).get(_SIMPLE + "defaultrequeuerejected") is False or str(f.yml(YML).get(_SIMPLE + "acknowledgemode")).lower() == "manual"),
      "the queue declaration and default-requeue-rejected", "declare .deadLetterExchange(\"orders.dlx\") and set default-requeue-rejected: false")],
    "Unacknowledged messages stay with the consumer. A poison message needs a dead-letter destination, not endless redelivery.",
    evidence={"logs/rabbitmqctl.txt": "name    messages_ready  messages_unacknowledged  consumers\norders  0               18342                    1\n"},
    keep=[("the listener still consumes the durable orders queue", lambda f: f.java(_OL).has(r'@ RabbitListener \( queues = "orders" \)')
           and "process ( order )" in f.java(_OL).body("onOrder") and f.java(_RC).has(r'durable \( "orders" \)'))])
