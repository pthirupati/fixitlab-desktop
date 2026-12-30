"""Consoles added for the delivery lessons (see lessons/rest_delivery.py).

The SQL consoles are the engines of lesson_consoles_more.py with databases written for these lessons.  Each command
is its own client session, as it is with the real `sqlite3`, `mysql -e` and `psql -c`: an unfinished transaction,
a session setting or `SET ROLE` does not survive to the next command.
"""
from __future__ import annotations

import difflib
import shlex
import sqlite3

import yaml

from common import sql_guard

from .lesson_consoles import Console
from .lesson_consoles_more import MeshConsole, MonitoringConsole, MysqlConsole, OtelConsole, PostgresConsole, SqlConsole

_LIBRARY = """
CREATE TABLE members (id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL);
INSERT INTO members (id, name, email) VALUES (1,'Asha','asha@example.test'),(2,'Ben','ben@example.test'),
 (3,'Chen','chen@example.test'),(4,'Benjamin','ben@example.test');
CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT NOT NULL, copies INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 1);
INSERT INTO books (id, title, copies) VALUES (1,'Networks',3),(2,'Kernels',2),(3,'Databases',4),(4,'Compilers',1);
CREATE TABLE loans (id INTEGER PRIMARY KEY, member_id INTEGER NOT NULL, book_id INTEGER NOT NULL, loaned TEXT NOT NULL, returned TEXT);
INSERT INTO loans (id, member_id, book_id, loaned, returned) VALUES (1,1,1,'2026-11-02','2026-11-09'),
 (2,2,3,'2026-11-20',NULL),(3,3,1,'2026-12-01',NULL),(4,1,2,'2026-12-03','2026-12-10'),(5,4,3,'2026-12-12',NULL);
CREATE TABLE fines (member_id INTEGER PRIMARY KEY, amount INTEGER NOT NULL);
INSERT INTO fines (member_id, amount) VALUES (1,0),(2,12),(3,5),(4,0);
CREATE TABLE payments (member_id INTEGER NOT NULL, amount INTEGER NOT NULL, paid TEXT NOT NULL);
INSERT INTO payments (member_id, amount, paid) VALUES (1,8,'2026-12-29');
CREATE TABLE fines_nightly (member_id INTEGER PRIMARY KEY, amount INTEGER NOT NULL);
INSERT INTO fines_nightly (member_id, amount) VALUES (1,8),(2,12),(3,5),(4,20);
"""

_FLEET = """
CREATE TABLE devices (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, watts INTEGER NOT NULL,
 status TEXT NOT NULL, meta TEXT NOT NULL);
INSERT INTO devices (id, name, kind, watts, status, meta) VALUES
 (1,'sw-a1','switch',150,'ok','{"rack":"r1","owner":"net"}'),
 (2,'srv-a1','server',650,'ok','{"rack":"r1","owner":"platform"}'),
 (3,'srv-a2','server',700,'fault','{"rack":"r1","owner":"platform"}'),
 (4,'srv-b1','server',620,'ok','{"rack":"r2","owner":"data"}'),
 (5,'pdu-b1','pdu',40,'ok','{"rack":"r2","owner":"facilities"}'),
 (6,'srv-b2','server',710,'fault','{"rack":"r2","owner":"data"}');
CREATE TABLE places (id INTEGER PRIMARY KEY, name TEXT NOT NULL, parent_id INTEGER);
INSERT INTO places (id, name, parent_id) VALUES (1,'lon',NULL),(2,'hall-1',1),(3,'r1',2),(4,'r2',2),(5,'fra',NULL),(6,'r9',5);
CREATE TABLE tickets (id INTEGER PRIMARY KEY, device_id INTEGER NOT NULL REFERENCES devices(id), note TEXT NOT NULL);
INSERT INTO tickets (id, device_id, note) VALUES (1,3,'fan'),(2,6,'psu'),(3,42,'old import'),(4,77,'old import');
CREATE TABLE counters (name TEXT PRIMARY KEY, total INTEGER NOT NULL);
INSERT INTO counters (name, total) VALUES ('reboots',4),('alerts',9);
"""

_SHOP = """
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
INSERT INTO customers (id, name) VALUES (1,'Northwind'),(2,'Contoso'),(3,'Fabrikam');
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL, total INTEGER NOT NULL, status TEXT NOT NULL);
INSERT INTO orders (id, customer_id, total, status) VALUES (1,1,120,'paid'),(2,2,80,'paid'),(3,1,45,'new'),
 (4,3,200,'cancelled'),(5,2,310,'paid'),(6,3,95,'new');
CREATE TABLE stock (sku VARCHAR(20) PRIMARY KEY, qty INT NOT NULL);
INSERT INTO stock (sku, qty) VALUES ('cable',40),('disk',6),('fan',0);
CREATE TABLE replica_positions (replica VARCHAR(20), reading_log VARCHAR(40));
INSERT INTO replica_positions (replica, reading_log) VALUES ('replica-1','mysql-bin.000009'),('replica-2','mysql-bin.000007');
CREATE USER 'batch'@'%' IDENTIFIED BY 'Lesson-Only-1';
GRANT ALL PRIVILEGES ON *.* TO 'batch'@'%';
CREATE USER 'intern'@'%' IDENTIFIED BY 'Lesson-Only-2';
GRANT SELECT ON lab.orders TO 'intern'@'%';
INSERT INTO information_schema.processlist VALUES (57,'batch','10.0.0.8','lab','Query',940,'executing','UPDATE orders SET total = total');
INSERT INTO information_schema.processlist VALUES (61,'app','10.0.0.9','lab','Query',300,'Waiting for table metadata lock','SELECT * FROM orders');
INSERT INTO information_schema.processlist VALUES (64,'app','10.0.0.9','lab','Sleep',2,'',NULL);
INSERT INTO __lab.binlogs (Log_name, File_size) VALUES ('mysql-bin.000005',1073741824),('mysql-bin.000006',1073741824),
 ('mysql-bin.000007',1073741824),('mysql-bin.000008',1073741824),('mysql-bin.000009',52428800);
"""

_HELPDESK = """
CREATE TABLE agents (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, team TEXT NOT NULL);
INSERT INTO agents (id, name, team) VALUES (1,'mira','network'),(2,'theo','platform'),(3,'noor','platform');
CREATE TABLE tickets (id INTEGER PRIMARY KEY, agent_id INTEGER, priority TEXT NOT NULL, status TEXT NOT NULL, title TEXT NOT NULL);
INSERT INTO tickets (id, agent_id, priority, status, title) VALUES (1,1,'high','open','uplink flapping'),
 (2,2,'low','closed','rename host'),(3,2,'high','open','disk full'),(4,NULL,'medium','open','new laptop'),
 (5,3,'high','open','certificate expiry'),(6,2,'medium','open','slow builds');
CREATE ROLE report LOGIN;
INSERT INTO pg_catalog.pg_stat_activity (datname, pid, usename, application_name, state, query) VALUES
 ('lab',5100,'report','export-job','idle in transaction','LOCK TABLE tickets');
INSERT INTO pg_catalog.pg_stat_activity (datname, pid, usename, application_name, wait_event_type, wait_event, state, query) VALUES
 ('lab',5101,'app','web','Lock','relation','active','ALTER TABLE tickets ADD COLUMN due TEXT');
INSERT INTO pg_catalog.pg_stat_activity (datname, pid, usename, application_name, state, query) VALUES
 ('lab',5102,'app','web','idle','SELECT 1');
INSERT INTO pg_catalog.pg_locks (locktype, relation, pid, mode, granted) VALUES ('relation','tickets',5100,'AccessExclusiveLock',1);
INSERT INTO pg_catalog.pg_locks (locktype, relation, pid, mode, granted) VALUES ('relation','tickets',5101,'AccessExclusiveLock',0);
"""

_TELEMETRY = """
CREATE TABLE daily (service TEXT NOT NULL, day INTEGER NOT NULL, requests INTEGER NOT NULL, errors INTEGER NOT NULL);
INSERT INTO daily (service, day, requests, errors) VALUES
 ('search',1,1000,10),('search',2,1100,11),('search',3,900,9),('search',4,1000,10),('search',5,1000,10),
 ('search',6,1100,11),('search',7,900,9),('search',8,1000,10),('search',9,4200,42),('search',10,1000,10),
 ('billing',1,100,4),('billing',2,100,6),('billing',3,100,5),('billing',4,100,5),('billing',5,100,5),
 ('billing',6,100,4),('billing',7,100,6),('billing',8,100,5),('billing',9,100,5),('billing',10,100,5);
CREATE TABLE timings (service TEXT NOT NULL, ms INTEGER NOT NULL);
INSERT INTO timings (service, ms) VALUES ('search',20),('search',22),('search',21),('search',23),('search',900),
 ('billing',180),('billing',190),('billing',200),('billing',210),('billing',220);
CREATE TABLE owners (service TEXT PRIMARY KEY, team TEXT NOT NULL);
INSERT INTO owners (service, team) VALUES ('search','discovery');
CREATE TABLE scores (id INTEGER PRIMARY KEY, actual INTEGER NOT NULL, predicted INTEGER NOT NULL);
INSERT INTO scores (id, actual, predicted) VALUES (1,1,1),(2,1,1),(3,1,1),(4,1,0),(5,1,0),(6,1,0),(7,0,1),
 (8,0,0),(9,0,0),(10,0,0),(11,0,0),(12,0,0);
CREATE TABLE sessions (source TEXT NOT NULL, region TEXT NOT NULL, users INTEGER NOT NULL);
INSERT INTO sessions (source, region, users) VALUES ('train','emea',500),('train','amer',400),('train','apac',100),
 ('live','emea',450),('live','amer',150),('live','apac',400);
"""


class _OwnData:
    """Fill the lesson's database from a script written here instead of the shared fixtures."""

    script = ""

    def open(self):
        from apps.labs import sql_dialect

        self.sql = sql_dialect
        self.con = sqlite3.connect(":memory:", isolation_level=None, factory=sql_guard.GuardedConnection,
                                   check_same_thread=False)
        self.db = sql_dialect.Engine(self.con, self.dialect)
        for stmt in sql_dialect.split_statements(self.script, self.dialect):
            self.db.execute(stmt)
        self.db.lock()
        sqlite3.Connection.set_authorizer(self.con, None)
        sql_guard.confine(self.con)

    def run(self, command):
        try:
            return super().run(command)
        finally:
            self._end_session()

    def _end_session(self):
        if self.con.in_transaction:
            self.con.execute("ROLLBACK")
        self.db.xact = False
        self.db.role = None
        self.db.session_vars.clear()
        self.db.user_vars.clear()
        if self.dialect == "sqlite":
            self.con.execute("PRAGMA foreign_keys=OFF")


class LibraryDb(_OwnData, SqlConsole):
    script = _LIBRARY


class FleetDb(_OwnData, SqlConsole):
    script = _FLEET


class TelemetryDb(_OwnData, SqlConsole):
    script = _TELEMETRY


class ShopDb(_OwnData, MysqlConsole):
    script = _SHOP


class HelpdeskDb(_OwnData, PostgresConsole):
    script = _HELPDESK


# ------------------------------------------------------------------------------------------------ GitOps
FLEET_ROOT, LIVE_ROOT = "/srv/fleet", "/srv/live"
UNHEALTHY_IMAGES = ("registry.internal/cart:2.4.0",)   # this release crashes on start


class ArgoConsole(Console):
    """A small model of Argo CD: desired state is the pushed commit of /srv/fleet (one folder per application),
    live state is /srv/live/<application>.  `apps/<name>.yaml` in the repository may switch on automated sync."""

    programs = ("argocd",)

    def open(self):
        self.synced: dict = {name: self._revision()["hash"] for name in self._apps()}

    def alive(self):
        return True

    def tasks(self):
        return []

    def _revision(self) -> dict:
        repo = self.env.state.git.repo_for(FLEET_ROOT)
        commits = repo.commits("main")
        return commits[max(repo.pushed_counts.get("main", 0), 1) - 1]

    def _apps(self) -> list[str]:
        names = {path.split("/")[0] for path in self._revision()["files"] if "/" in path}
        return sorted(names - {"apps"})

    def _desired(self, app: str) -> dict:
        prefix = app + "/"
        return {p[len(prefix):]: c for p, c in self._revision()["files"].items() if p.startswith(prefix)}

    def _live(self, app: str) -> dict:
        prefix = f"{LIVE_ROOT}/{app}/"
        return {p[len(prefix):]: n.get("content") or "" for p, n in self.env.state.vfs.items()
                if p.startswith(prefix) and isinstance(n, dict) and n.get("type") == "file"}

    def _state(self, app: str) -> dict:
        """File name to sync status."""
        desired, live = self._desired(app), self._live(app)
        out = {}
        for name in sorted(set(desired) | set(live)):
            if name not in live:
                out[name] = "OutOfSync (missing)"
            elif name not in desired:
                out[name] = "OutOfSync (requires pruning)"
            else:
                out[name] = "Synced" if live[name].rstrip() == desired[name].rstrip() else "OutOfSync"
        return out

    def _sync(self, app: str, prune: bool) -> list[str]:
        desired, lines = self._desired(app), []
        for name, status in self._state(app).items():
            path = f"{LIVE_ROOT}/{app}/{name}"
            if name not in desired:
                if prune:
                    self.env.state.vfs.pop(path, None)
                    lines.append(f"{name}  pruned")
                else:
                    lines.append(f"{name}  ignored (requires pruning)")
            elif status != "Synced":
                self.env.state.write_file(path, desired[name])
                lines.append(f"{name}  configured")
        self.synced[app] = self._revision()["hash"]
        return lines

    def _automated(self, app: str) -> dict | None:
        try:
            manifest = yaml.safe_load(self._revision()["files"].get(f"apps/{app}.yaml", ""))
            policy = manifest["spec"]["syncPolicy"]["automated"]
        except (yaml.YAMLError, KeyError, TypeError, RecursionError):
            return None
        return policy if isinstance(policy, dict) else {}

    def _reconcile(self):
        for app in self._apps():
            policy = self._automated(app)
            if policy is None:
                continue
            if policy.get("selfHeal") is True or self.synced.get(app) != self._revision()["hash"]:
                self._sync(app, policy.get("prune") is True)

    def after_shell(self):
        self._reconcile()

    def _summary(self, app: str) -> tuple[str, str]:
        sync = "Synced" if all(v == "Synced" for v in self._state(app).values()) else "OutOfSync"
        broken = any(f"image: {image}" in text for text in self._live(app).values() for image in UNHEALTHY_IMAGES)
        return sync, "Degraded" if broken else "Healthy"

    def run(self, command):
        try:
            words = shlex.split(command)
        except ValueError:
            return "argocd: unbalanced quotes", 1
        self._reconcile()
        flags = [w for w in words[1:] if w.startswith("-")]
        args = [w for w in words[1:] if not w.startswith("-")]
        if args[:2] == ["app", "list"]:
            rows = ["NAME          SYNC       HEALTH"]
            rows += [f"{a:<13} {self._summary(a)[0]:<10} {self._summary(a)[1]}" for a in self._apps()]
            return "\n".join(rows), 0
        if len(args) != 3 or args[0] != "app" or args[1] not in ("get", "diff", "sync"):
            return "usage: argocd app list | get NAME | diff NAME | sync NAME [--prune]", 1
        verb, app = args[1], args[2]
        if app not in self._apps():
            return f"rpc error: application '{app}' does not exist", 20
        revision = self._revision()["hash"][:7]
        if verb == "diff":
            desired, live, out = self._desired(app), self._live(app), []
            for name, status in self._state(app).items():
                if status == "Synced":
                    continue
                old, new = live.get(name, "").splitlines(), desired.get(name, "").splitlines()
                out.append(f"===== {app}/{name} =====")
                for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new).get_opcodes():
                    if tag != "equal":
                        out += [f"< {line}" for line in old[i1:i2]] + [f"> {line}" for line in new[j1:j2]]
            return "\n".join(out), 1 if out else 0
        done = self._sync(app, "--prune" in flags) if verb == "sync" else []
        sync, health = self._summary(app)
        out = [f"Name:           {app}", f"Sync Status:    {sync} (main {revision})", f"Health Status:  {health}"]
        out += done if verb == "sync" else [f"{name}  {status}" for name, status in self._state(app).items()]
        return "\n".join(out), 0


# ------------------------------------------------------------------------------------------------ Prometheus and Grafana
_PROM, _ALERTS, _RECORD = "/etc/prometheus/prometheus.yml", "/etc/prometheus/rules/alerts.yml", "/etc/prometheus/rules/recording.yml"

_PROM_HEAD = """\
global:
  scrape_interval: 30s
  evaluation_interval: 30s

rule_files:
  - /etc/prometheus/rules/*.yml

alerting:
  alertmanagers:
    - static_configs:
        - targets: ['alertmanager:9093']

scrape_configs:
  - job_name: prometheus
    static_configs:
      - targets: ['localhost:9090']
"""


def _job(name: str, targets: str) -> str:
    return f"  - job_name: {name}\n    static_configs:\n      - targets: [{targets}]\n"


def _billing_world(world: dict) -> None:
    """Two billing API copies (the second one failing), a ledger API and a database host."""
    world["hosts"].update({"billing-1": "10.0.7.11", "billing-2": "10.0.7.12", "ledger-1": "10.0.7.21", "db-1": "10.0.7.31"})
    world["listeners"] = {
        "localhost:9090": {"kind": "prom"}, "alertmanager:9093": {"kind": "alertmanager"},
        "billing-1:8080": {"kind": "app", "params": {"rps": 30.0, "err_ratio": 0.002}},
        "billing-2:8080": {"kind": "app", "params": {"rps": 20.0, "err_ratio": 0.12}},
        "ledger-1:8080": {"kind": "app", "params": {"rps": 5.0, "err_ratio": 0.001}},
        "db-1:9100": {"kind": "node", "params": {"cpu_busy": 0.2, "disk_free": 0.2, "disk_slope": -2.0e6}},
    }


def _metrics(*jobs: str, **kw):
    def build() -> dict:
        config = _PROM_HEAD + "".join(jobs)
        files = {_PROM: config, _ALERTS: "groups: []\n", _RECORD: "groups: []\n"}
        return {"files": files, "world": _billing_world, **kw}
    return build


_BOTH = _job("billing", "billing-1:8080, billing-2:8080")
_HOSTS = _job("node", "db-1:9100")


def _edited_but_rejected() -> dict:
    """The file on disk has a new target and a misspelt field; Prometheus still runs the previous file."""
    good = _metrics(_job("billing", "billing-1:8080"))()
    edited = dict(good["files"])
    edited[_PROM] = _PROM_HEAD + _BOTH + "    scrape_intervall: 15s\n"
    return {"files": edited, "running_files": good["files"], "world": _billing_world}


MONITORING_WORLDS = {
    "delivery-prom-one-target": _metrics(_job("billing", "billing-1:8080")),
    "delivery-prom-billing": _metrics(_BOTH),
    "delivery-prom-no-ledger": _metrics(_BOTH),
    "delivery-prom-rejected": _edited_but_rejected,
    "delivery-prom-disk": _metrics(_BOTH, _HOSTS),
}


_RATIO_BY_COPY = ('sum by (instance) (rate(http_requests_total{job="billing",code="500"}[5m])) / '
                  'sum by (instance) (rate(http_requests_total{job="billing"}[5m]))')
_RATIO_OVERALL = ('sum(rate(http_requests_total{job="billing",code="500"}[5m])) / '
                  'sum(rate(http_requests_total{job="billing"}[5m]))')


def _disk_world(world: dict) -> None:
    _billing_world(world)
    world["hosts"]["db-2"] = "10.0.7.32"
    world["listeners"]["db-2:9100"] = {"kind": "node", "params": {"cpu_busy": 0.1, "disk_free": 0.6}}


def _panel(pid: int, title: str, kind: str, expr: str, unit: str = "short") -> dict:
    return {"id": pid, "title": title, "type": kind, "datasource": "prom-main", "unit": unit, "expr": expr}


def _rule(uid: str, title: str, expr: str, value: float, hold: str, **extra) -> dict:
    return {"uid": uid, "title": title, "folder": "Billing", "datasource": "prom-main", "expr": expr,
            "threshold": {"type": "gt", "value": value}, "for": hold, "labels": {"severity": "critical"}, **extra}


def _grafana(dashboards: tuple = (), rules: tuple = (), world=_billing_world, jobs: tuple = (_BOTH,)):
    def build() -> dict:
        from apps.vmware_sim import monitoring_labs

        grafana = monitoring_labs.base_grafana()
        grafana["dashboards"] = [dict(d) for d in dashboards]
        grafana["alert_rules"] = [dict(r) for r in rules]
        return {**_metrics(*jobs)(), "world": world, "grafana": grafana}
    return build


_BOARD = {"uid": "billing", "title": "Billing", "folder": "Billing", "templating": [], "panels": [
    _panel(1, "Request rate", "timeseries", 'sum(rate(http_requests_total{job="biling"}[$__rate_interval]))', "reqps"),
    _panel(2, "Copies up", "stat", 'up{job="billing"}'),
    _panel(3, "Errors of one copy", "timeseries",
           'sum(rate(http_requests_total{job="billing",code="500",instance="billing-1:8080"}[$__rate_interval]))', "reqps"),
    _panel(4, "Requests by copy", "timeseries", 'sum by (instance) (rate(http_requests_total{job="billing"}[30s]))', "reqps")]}


MONITORING_WORLDS.update({
    "delivery-graf-board": _grafana(dashboards=(_BOARD,)),
    "delivery-graf-threshold": _grafana(rules=(_rule("errors", "BillingErrorRatio", _RATIO_BY_COPY, 5, "0s"),)),
    "delivery-graf-message": _grafana(rules=(_rule("errors", "BillingErrorRatio", _RATIO_BY_COPY, 0.05, "0s",
                                                   annotations={"summary": "High errors on {{ $labels.host }}"}),)),
    "delivery-graf-average": _grafana(rules=(_rule("errors", "BillingErrorRatio", _RATIO_OVERALL, 0.05, "5m"),)),
    "delivery-graf-disk": _grafana(rules=(_rule(
        "disk", "DiskSpaceLow", 'node_filesystem_avail_bytes{mountpoint="/var"} / node_filesystem_size_bytes{mountpoint="/var"}',
        0.25, "0s"),), world=_disk_world, jobs=(_job("node", "db-1:9100, db-2:9100"),)),
})


class MetricsConsole(MonitoringConsole):
    """`prom` and `grafana` over a monitoring world written for these lessons (MONITORING_WORLDS, by lesson key)."""

    def open(self):
        from apps.vmware_sim import monitoring_engine, monitoring_labs

        self.engine = monitoring_engine
        # A graded session supplies the model's action handling; its world is then replaced by this lesson's own.
        entry = monitoring_engine._ensure_session(self.sid, "graf-alert-pipeline")  # noqa: SLF001
        entry["state"]["mon"] = monitoring_labs.new_mon(**MONITORING_WORLDS[self.slug]())
        monitoring_engine._save_session(self.sid, entry)  # noqa: SLF001
        self.before_shell()

    def alive(self):
        return self.engine._load_session(self.sid) is not None  # noqa: SLF001

    def tasks(self):
        return []


# ------------------------------------------------------------------------------------------------ OpenTelemetry
def _collector(*, processors: str = "[memory_limiter, batch]", traces: str = "[otlp/tempo]", tempo: str = "tempo:4317",
               extra_processors: str = "", connectors: str = "", logs: bool = True) -> str:
    """A small Collector configuration; `service.pipelines` is last so a lesson can append a pipeline to it."""
    text = (
        "receivers:\n  otlp:\n    protocols:\n      grpc:\n        endpoint: 0.0.0.0:4317\n      http:\n        endpoint: 0.0.0.0:4318\n"
        "processors:\n  memory_limiter:\n    check_interval: 1s\n    limit_mib: 400\n    spike_limit_mib: 100\n  batch: {}\n"
        + extra_processors +
        f"exporters:\n  otlp/tempo:\n    endpoint: {tempo}\n    tls:\n      insecure: true\n"
        "  prometheus:\n    endpoint: 0.0.0.0:8889\n  otlphttp/loki:\n    endpoint: http://loki:3100/otlp\n  debug: {}\n"
        + connectors +
        "service:\n  pipelines:\n"
        f"    traces:\n      receivers: [otlp]\n      processors: {processors}\n      exporters: {traces}\n"
        "    metrics:\n      receivers: [otlp]\n      processors: [memory_limiter, batch]\n      exporters: [prometheus]\n"
    )
    if logs:
        text += "    logs:\n      receivers: [otlp]\n      processors: [memory_limiter, batch]\n      exporters: [otlphttp/loki]\n"
    return text


_STAGING = ("  resource:\n    attributes:\n      - key: deployment.environment\n        value: staging\n"
            "        action: upsert\n")

# lesson key -> (collector.yaml, per-service environment overrides)
OTEL_WORLDS = {
    "delivery-otel-debug": (_collector(traces="[debug]"), {}),
    "delivery-otel-name": (_collector(), {"checkout": {"OTEL_SERVICE_NAME": None}}),
    "delivery-otel-environment": (_collector(extra_processors=_STAGING), {}),
    "delivery-otel-sampling": (_collector(), {}),
    "delivery-otel-spanmetrics": (_collector(connectors="connectors:\n  spanmetrics: {}\n"), {}),
    "delivery-otel-logs": (_collector(logs=False), {}),
    "delivery-otel-export": (_collector(tempo="tempo:4318"), {}),
    "delivery-otel-crash": (_collector(processors="[memory_limiter, resource, batch]"), {}),
}


class TelemetryPipelineConsole(OtelConsole):
    """`kubectl`, `otelcol` and `backend` over a Collector configuration written for these lessons."""

    def open(self):
        from apps.vmware_sim import cfglab, otel_engine, otel_labs, otel_labs_a

        self.engine = otel_engine
        entry = otel_engine._ensure(self.sid, "")  # noqa: SLF001
        collector, overrides = OTEL_WORLDS[self.slug]
        otel_labs.setup(entry["state"], otel_labs_a.world(), collector, otel_labs.svc_yaml(overrides))
        entry["state"]["graded"] = False
        cfglab.save_session("otel", self.sid, entry)
        self.before_shell()

    def alive(self):
        from apps.vmware_sim import cfglab

        return cfglab.load_session("otel", self.sid) is not None

    def tasks(self):
        return []


# ------------------------------------------------------------------------------------------------ Service mesh
def _catalog_dr() -> str:
    return ("apiVersion: networking.istio.io/v1\nkind: DestinationRule\nmetadata:\n  name: catalog\n  namespace: shop\n"
            "spec:\n  host: catalog\n  subsets:\n    - name: v1\n      labels:\n        version: v1\n"
            "    - name: v2\n      labels:\n        version: v2\n")


def _route(name: str, subset: str = "") -> str:
    """A VirtualService whose last lines are the one route, so a lesson can append keys to it."""
    return (f"apiVersion: networking.istio.io/v1\nkind: VirtualService\nmetadata:\n  name: {name}\n  namespace: shop\n"
            f"spec:\n  hosts: [{name}]\n  http:\n    - route:\n        - destination:\n            host: {name}\n"
            + (f"            subset: {subset}\n" if subset else ""))


_EMPTY = "# Write your objects here, then: kubectl apply -f <this file>\n"

# lesson key -> (manifest files, manifests not applied at start, payments behaviour, outbound policy)
MESH_WORLDS = {
    "delivery-mesh-pin": ({"routing.yaml": _catalog_dr() + "---\n" + _route("catalog", "v2")}, ("routing.yaml",), {}, "ALLOW_ANY"),
    "delivery-mesh-testers": ({"subsets.yaml": _catalog_dr(), "routing.yaml": _route("catalog", "v1")}, (), {}, "ALLOW_ANY"),
    "delivery-mesh-timeout": ({"routing.yaml": _route("payments")}, (), {"latency_ms": 5000}, "ALLOW_ANY"),
    "delivery-mesh-retries": ({"routing.yaml": _route("payments")}, (), {"fail_every": 3}, "ALLOW_ANY"),
    "delivery-mesh-callers": ({"authz.yaml": _EMPTY}, (), {}, "ALLOW_ANY"),
    "delivery-mesh-mirror": ({"subsets.yaml": _catalog_dr(), "routing.yaml": _route("catalog", "v1")}, (), {}, "ALLOW_ANY"),
    "delivery-mesh-fault": ({"routing.yaml": _route("payments")}, (), {}, "ALLOW_ANY"),
    "delivery-mesh-egress": ({"egress.yaml": _EMPTY}, (), {}, "REGISTRY_ONLY"),
}


class ShopMeshConsole(MeshConsole):
    """`kubectl`, `istioctl` and `curl` (run from the sleep pod) over a small shop mesh written for these lessons."""

    programs = ("kubectl", "istioctl", "curl")

    def open(self):
        from apps.vmware_sim import cfglab, mesh_engine, mesh_labs as mesh

        self.engine = mesh_engine
        files, unapplied, payments, outbound = MESH_WORLDS[self.slug]
        deploys = [mesh.deploy("sleep", "shop", "sleep"), mesh.deploy("storefront", "shop", "storefront"),
                   mesh.deploy("reporting", "shop", "reporting"),
                   mesh.deploy("catalog-v1", "shop", "catalog", replicas=2), mesh.deploy("catalog-v2", "shop", "catalog", version="v2"),
                   mesh.deploy("payments", "shop", "payments", behavior=dict(payments))]
        services = [mesh.service("catalog", "shop", "catalog"), mesh.service("payments", "shop", "payments")]
        world = mesh.make_world(deploys, services, {"shop": {}, "istio-system": {}})
        entry = mesh_engine._ensure(self.sid, "")  # noqa: SLF001
        mesh.setup(entry["state"], world, dict(files), {"shop": {"istio-injection": "enabled"}}, outbound=outbound, raw=unapplied)
        entry["state"]["graded"] = False
        cfglab.save_session("mesh", self.sid, entry)
        self.before_shell()

    def alive(self):
        from apps.vmware_sim import cfglab

        return cfglab.load_session("mesh", self.sid) is not None

    def tasks(self):
        return []


CONSOLES: dict = {
    "delivery-argo": ArgoConsole,
    "delivery-library": LibraryDb, "delivery-fleet": FleetDb, "delivery-telemetry": TelemetryDb,
    "delivery-shop": ShopDb, "delivery-helpdesk": HelpdeskDb,
}
CONSOLES.update({key: MetricsConsole for key in MONITORING_WORLDS})
CONSOLES.update({key: TelemetryPipelineConsole for key in OTEL_WORLDS})
CONSOLES.update({key: ShopMeshConsole for key in MESH_WORLDS})
