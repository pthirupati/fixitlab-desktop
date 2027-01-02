"""MySQL, PostgreSQL, Prometheus, PeopleSoft and Nmap topic labs."""
from __future__ import annotations

import re

from .dev_common import check, code, dumps, load, runs, text, wr
from .devkit import command_fail, dlab, ok

# ------------------------------------------------------------------------------------------------ MySQL: stored procedure

_PROC_BAD = """DELIMITER //
CREATE PROCEDURE transfer(IN src INT, IN dst INT, IN amount DECIMAL(10,2))
BEGIN
  UPDATE accounts SET balance = balance - amount WHERE id = src;
  UPDATE accounts SET balance = balance + amount WHERE id = dst;
END //
DELIMITER ;
"""
_PROC_GOOD = """DELIMITER //
CREATE PROCEDURE transfer(IN src INT, IN dst INT, IN amount DECIMAL(10,2))
BEGIN
  DECLARE current DECIMAL(10,2);
  DECLARE EXIT HANDLER FOR SQLEXCEPTION BEGIN ROLLBACK; RESIGNAL; END;
  START TRANSACTION;
  SELECT balance INTO current FROM accounts WHERE id = src FOR UPDATE;
  IF current < amount THEN
    SIGNAL SQLSTATE "45000" SET MESSAGE_TEXT = "insufficient funds";
  END IF;
  UPDATE accounts SET balance = balance - amount WHERE id = src;
  UPDATE accounts SET balance = balance + amount WHERE id = dst;
  COMMIT;
END //
DELIMITER ;
"""


def _proc(state) -> dict:
    s = re.sub(r"\s+", " ", code(state, "transfer.sql").upper())

    def at(pattern):
        m = re.search(pattern, s)
        return m.start() if m else -1

    start, commit = at(r"START TRANSACTION"), at(r"COMMIT;")
    debit, credit = at(r"UPDATE ACCOUNTS SET BALANCE = BALANCE - AMOUNT"), at(r"UPDATE ACCOUNTS SET BALANCE = BALANCE \+ AMOUNT")
    lock, guard = at(r"FOR UPDATE"), at(r"IF \w+ < AMOUNT THEN SIGNAL SQLSTATE")
    return {"atomic": 0 <= start < debit < credit < commit and bool(re.search(r"EXIT HANDLER FOR SQLEXCEPTION( BEGIN)? ROLLBACK", s)),
            "guard": 0 <= start < lock < guard < debit}


def procedure_test(state, args):
    got = _proc(state)
    rows = [("failure after the debit leaves balances unchanged", got["atomic"]), ("a transfer larger than the balance is refused, also under concurrency", got["guard"])]
    out = "\n".join(f"{'ok  ' if good else 'FAIL'} {name}" for name, good in rows)
    return ok(out) if all(g for _, g in rows) else command_fail(out)


dlab("mysql", "mysql-stored-procedure-transaction", "hard", "A Failed Transfer Left Money Debited but Never Credited",
     ticket="The billing database lost the second half of a transfer when the connection dropped.",
     symptom="The transfer procedure runs two updates with no transaction, error handler or balance check.",
     files={"transfer.sql": _PROC_BAD, "schema.sql": "CREATE TABLE accounts (id INT PRIMARY KEY, balance DECIMAL(10,2) NOT NULL) ENGINE=InnoDB;\n"},
     editable=("transfer.sql",), tools={"procedure-test": procedure_test},
     tasks=[("Both updates commit together or roll back on any error", lambda s: check(_proc(s)["atomic"], "no transaction around both updates with an EXIT HANDLER that rolls back")),
            ("The source balance is locked and checked before the debit", lambda s: check(_proc(s)["guard"], "lock the source row FOR UPDATE and SIGNAL when it is too small"))],
     fix=[wr("transfer.sql", _PROC_GOOD), "procedure-test"],
     partial=[["sed -i 's/^BEGIN$/BEGIN\\nSTART TRANSACTION;/' /root/work/transfer.sql"]],
     hints=["`procedure-test` lists which guarantees fail.", "In MySQL each statement commits by itself unless a transaction is open.",
            "A procedure needs START TRANSACTION, COMMIT and DECLARE EXIT HANDLER FOR SQLEXCEPTION to ROLLBACK.",
            "Also SELECT balance INTO a variable FOR UPDATE and SIGNAL SQLSTATE 45000 when it is below amount."],
     learn=["Transactions and handlers in a stored procedure", "Row locks before a check"],
     change="database", limits="No MySQL server runs the procedure: procedure-test reads these statements and their order.")

# ------------------------------------------------------------------------------------------------ MySQL: ProxySQL

_RULES_BAD = "writer_hostgroup: 10\nreader_hostgroup: 20\nquery_rules:\n  - {rule_id: 1, match: '^SELECT', destination: 20, apply: 1}\n  - {rule_id: 2, match: '^SELECT .* FOR UPDATE', destination: 10, apply: 1}\ndefault_hostgroup: 20\n"
_RULES_GOOD = "writer_hostgroup: 10\nreader_hostgroup: 20\nquery_rules:\n  - {rule_id: 1, match: \"^SELECT .* FOR UPDATE\", destination: 10, apply: 1}\n  - {rule_id: 2, match: \"^SELECT\", destination: 20, apply: 1}\ndefault_hostgroup: 10\n"
_QUERIES = {"SELECT * FROM orders WHERE id = 7": 20, "SELECT stock FROM items WHERE id = 3 FOR UPDATE": 10, "UPDATE items SET stock = 2 WHERE id = 3": 10, "INSERT INTO orders VALUES (1)": 10}


def _route(state, sql: str):
    cfg = load(state, "proxysql.yaml")
    try:
        for rule in sorted(cfg["query_rules"], key=lambda r: r["rule_id"]):
            if re.search(str(rule["match"])[:80], sql[:200]):
                return rule["destination"]
        return cfg["default_hostgroup"]
    except (KeyError, TypeError, re.error):
        return None


def proxysql_admin(state, args):
    if args[:1] != ["route"] or len(args) != 2:
        return command_fail('usage: proxysql-admin route "SQL"')
    got = _route(state, args[1])
    return ok(f"hostgroup {got}") if got is not None else command_fail("proxysql.yaml is not usable")


def _goes(group, *queries):
    return lambda s: check(all(_route(s, q) == group for q in queries), f"these should go to hostgroup {group}: " + "; ".join(queries))


dlab("mysql", "mysql-proxysql-read-write-split", "medium", "ProxySQL Sends Writes to the Read Replica",
     ticket="Orders fail with 'the MySQL server is running with the --read-only option' since ProxySQL was added. Writer is hostgroup 10, replica 20.",
     symptom="The default hostgroup is the replica and the SELECT rule swallows SELECT ... FOR UPDATE.",
     files={"proxysql.yaml": _RULES_BAD, "queries.sql": "\n".join(_QUERIES) + "\n"}, editable=("proxysql.yaml",), tools={"proxysql-admin": proxysql_admin},
     tasks=[("Writes go to the writer", _goes(10, "UPDATE items SET stock = 2 WHERE id = 3", "INSERT INTO orders VALUES (1)")),
            ("A locking read goes to the writer", _goes(10, "SELECT stock FROM items WHERE id = 3 FOR UPDATE")),
            ("Plain reads still use the replica", lambda s: check(_route(s, "SELECT * FROM orders WHERE id = 7") == 20 and _route(s, "DELETE FROM carts") == 10, "reads must use 20 and everything else 10"))],
     fix=[wr("proxysql.yaml", _RULES_GOOD), 'proxysql-admin route "UPDATE items SET stock = 2 WHERE id = 3"'],
     partial=[["sed -i 's/^default_hostgroup: 20/default_hostgroup: 10/' /root/work/proxysql.yaml"]],
     hints=["`proxysql-admin route` with an UPDATE, then with SELECT ... FOR UPDATE.", "Rules are tried by rule_id; apply: 1 stops at the first match.",
            "Put the narrower rule first and make the writer the default.", "FOR UPDATE rule as rule_id 1 to 10, ^SELECT as rule_id 2 to 20, default_hostgroup 10."],
     learn=["ProxySQL query rules and hostgroups"], change="config", limits="Only query routing by rule_id, match and default hostgroup is modelled.")

# ------------------------------------------------------------------------------------------------ PostgreSQL: row level security

_RLS_BAD = "-- invoices is shared by all tenants; the app sets app.tenant per request\nGRANT SELECT, INSERT ON invoices TO app;\n"
_RLS_GOOD = """-- invoices is shared by all tenants; the app sets app.tenant per request
GRANT SELECT, INSERT ON invoices TO app;
ALTER TABLE invoices ENABLE ROW LEVEL SECURITY;
ALTER TABLE invoices FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_rows ON invoices
  USING (tenant_id = current_setting($$app.tenant$$)::int)
  WITH CHECK (tenant_id = current_setting($$app.tenant$$)::int);
"""


def _rls(state) -> dict:
    s = re.sub(r"\s+", " ", code(state, "policy.sql").lower())
    on = "alter table invoices enable row level security" in s
    cond = r"tenant_id ?= ?current_setting\(\$\$app\.tenant\$\$(, ?\w+)?\)::int"
    using = on and bool(re.search(r"create policy \w+ on invoices.*using ?\( ?" + cond, s))
    return {"read": using, "write": using and (bool(re.search(r"with check ?\( ?" + cond, s)) or "with check" not in s),
            "owner": using and "alter table invoices force row level security" in s}


def rls_test(state, args):
    got = _rls(state)
    rows = [("tenant 2 reading sees only its own 2 rows", got["read"]), ("tenant 2 cannot insert a row for tenant 1", got["write"]), ("the table owner is filtered too", got["owner"])]
    out = "\n".join(f"{'ok  ' if g else 'FAIL'} {n}" for n, g in rows)
    return ok(out) if all(g for _, g in rows) else command_fail(out)


dlab("postgresql", "pg-row-level-security-tenants", "hard", "One Tenant Can Read Another Tenant's Invoices",
     ticket="A customer saw another company's invoices. The application connects as the table owner and sets app.tenant.",
     symptom="Nothing in the database restricts rows by tenant.",
     files={"policy.sql": _RLS_BAD, "data.txt": "invoices: 5 rows; tenant_id 1 has 3, tenant_id 2 has 2\n"}, editable=("policy.sql",), tools={"rls-test": rls_test},
     tasks=[("Reads are limited to the tenant in app.tenant", lambda s: check(_rls(s)["read"], "no enabled policy filtering on tenant_id")),
            ("Writes for another tenant are refused", lambda s: check(_rls(s)["write"], "the policy does not check new rows")),
            ("The policy also binds the table owner", lambda s: check(_rls(s)["owner"], "the owner bypasses row security unless it is forced"))],
     fix=[wr("policy.sql", _RLS_GOOD), "rls-test"],
     partial=[[wr("policy.sql", _RLS_GOOD.replace("ALTER TABLE invoices FORCE ROW LEVEL SECURITY;\n", ""))]],
     hints=["`rls-test` shows what each role can see.", "Row level security must be enabled on the table before a policy applies.",
            "CREATE POLICY ... USING (tenant_id = current_setting($$app.tenant$$)::int) WITH CHECK the same.",
            "ENABLE and FORCE ROW LEVEL SECURITY, then the policy."],
     learn=["Row level security policies", "Why owners need FORCE"], change="database", limits="No PostgreSQL server runs: rls-test reads the statements of policy.sql.")

# ------------------------------------------------------------------------------------------------ PostgreSQL: pg_upgrade

_PLAN_BAD = "old_version: 13\nnew_version: 16\nmode: copy\nrun_check_first: false\ninstall_extensions_in_new: []\nanalyze_after: false\n"
_PLAN_GOOD = "old_version: 13\nnew_version: 16\nmode: link\nrun_check_first: true\ninstall_extensions_in_new: [pg_stat_statements, postgis]\nanalyze_after: true\n"


def _upgrade(state) -> list:
    p = load(state, "upgrade.yaml")
    out = []
    if p.get("mode") != "link":
        out.append("copy mode needs 900 GB free; only 120 GB are free (use --link)")
    missing = {"postgis", "pg_stat_statements"} - set(p.get("install_extensions_in_new") or [])
    if missing:
        out.append("could not load library: " + ", ".join(sorted(missing)) + " is not installed for the new version")
    return out


def pg_upgrade_check(state, args):
    problems = _upgrade(state)
    if "--check" not in args:
        return command_fail("usage: pg_upgrade_plan --check")
    runs(state).append(["check", not problems])
    return command_fail("*failure*\n" + "\n".join(problems)) if problems else ok("*Clusters are compatible*")


def _checked(state):
    return check(not _upgrade(state) and any(r == ["check", True] for r in runs(state)) and load(state, "upgrade.yaml").get("run_check_first") is True, "run a passing --check before the upgrade, and keep it in the plan")


dlab("postgresql", "pg-upgrade-check-plan", "medium", "The PostgreSQL 13 to 16 Upgrade Plan Cannot Work",
     ticket="db-prod-01 must move from PostgreSQL 13 to 16 in a one hour window.",
     symptom="The plan copies 900 GB into 120 GB of free space and forgets the extensions the database uses.",
     files={"extensions.txt": "postgis, pg_stat_statements (installed in the 13 cluster)\ndata directory 900 GB, free space 120 GB\n", "upgrade.yaml": _PLAN_BAD},
     editable=("upgrade.yaml",), tools={"pg_upgrade_plan": pg_upgrade_check},
     tasks=[("The plan passes the compatibility check and keeps that step", _checked),
            ("Statistics are rebuilt after the upgrade", lambda s: check(load(s, "upgrade.yaml").get("analyze_after") is True and not _upgrade(s), "new clusters start without planner statistics: plan an analyze"))],
     fix=[wr("upgrade.yaml", _PLAN_GOOD), "pg_upgrade_plan --check"],
     partial=[["sed -i 's/mode: copy/mode: link/' /root/work/upgrade.yaml"]],
     hints=["`pg_upgrade_plan --check` lists the blockers.", "extensions.txt gives the extensions and the free space.",
            "Link mode needs little space; every extension library must exist for the new version.",
            "mode: link, both extensions, run_check_first: true, analyze_after: true, then --check."],
     learn=["pg_upgrade --check and --link", "What to do after an upgrade"], change="", limits="The upgrade is modelled as a plan check; no data directory is touched.")

# ------------------------------------------------------------------------------------------------ Prometheus: Thanos

_Q_BAD = "query:\n  stores: [sidecar-a:10901]\n  replica_labels: []\n"
_Q_GOOD = "query:\n  stores: [sidecar-a:10901, sidecar-b:10901]\n  replica_labels: [replica]\n"


def _thanos(state) -> dict:
    q = load(state, "thanos.yaml").get("query") or {}
    series = []
    for name in q.get("stores") or []:
        replica = {"sidecar-a:10901": "a", "sidecar-b:10901": "b"}.get(name)
        if replica:
            series.append({"job": "api", "instance": "api-prod-01", "replica": replica})
    if "replica" in (q.get("replica_labels") or []):
        series = [{"job": "api", "instance": "api-prod-01"}] if series else []
    return {"series": series, "stores": {s["replica"] for s in series if "replica" in s} or set(q.get("stores") or [])}


def thanos_query(state, args):
    got = _thanos(state)["series"]
    return ok("\n".join("up{" + ",".join(f'{k}="{v}"' for k, v in s.items()) + "} 1" for s in got) or "no series")


dlab("prometheus", "prom-thanos-dedup-replicas", "medium", "The Global View Shows Every Target Twice or Not at All",
     ticket="Two Prometheus replicas scrape the same targets; Thanos Query must show each once and survive losing either.",
     symptom="Query only reads one sidecar and does not know which label marks a replica.",
     files={"prometheus-labels.txt": "prometheus-a external_labels: {cluster: dc1, replica: a}  sidecar-a:10901\nprometheus-b external_labels: {cluster: dc1, replica: b}  sidecar-b:10901\n", "thanos.yaml": _Q_BAD},
     editable=("thanos.yaml",), tools={"thanos-query": thanos_query},
     tasks=[("Query reads both replicas", lambda s: check(len((load(s, "thanos.yaml").get("query") or {}).get("stores") or []) == 2 and {"sidecar-a:10901", "sidecar-b:10901"} <= set(load(s, "thanos.yaml")["query"]["stores"]), "one sidecar is not a store")),
            ("Each series appears once", lambda s: check(len(_thanos(s)["series"]) == 1 and "replica" not in _thanos(s)["series"][0], "the replica label is not deduplicated"))],
     fix=[wr("thanos.yaml", _Q_GOOD), "thanos-query up"],
     partial=[["sed -i 's/stores: \\[sidecar-a:10901\\]/stores: [sidecar-a:10901, sidecar-b:10901]/' /root/work/thanos.yaml"]],
     hints=["`thanos-query up` shows what the global view returns.", "Each replica adds the external label replica.",
            "Query needs every sidecar as a store and the replica label name.", "stores: both sidecars; replica_labels: [replica]."],
     learn=["Thanos Query stores and deduplication"], change="config", limits="Thanos Query is modelled for store selection and replica deduplication only.")

# ------------------------------------------------------------------------------------------------ Prometheus: Mimir

_MIMIR_BAD = "limits:\n  max_global_series_per_user: 150000\noverrides: {}\n"
_MIMIR_GOOD = "limits:\n  max_global_series_per_user: 150000\noverrides:\n  payments:\n    max_global_series_per_user: 400000\n"
_RW_BAD = "remote_write:\n  - url: http://mimir.mon:8080/api/v1/push\n"
_RW_GOOD = "remote_write:\n  - url: http://mimir.mon:8080/api/v1/push\n    headers:\n      X-Scope-OrgID: payments\n"


def _push(state) -> str:
    try:
        org = load(state, "prometheus.yml")["remote_write"][0].get("headers", {}).get("X-Scope-OrgID")
        cfg = load(state, "mimir.yaml")
        limit = ((cfg.get("overrides") or {}).get(org) or {}).get("max_global_series_per_user", cfg["limits"]["max_global_series_per_user"])
    except (KeyError, TypeError, IndexError, AttributeError):
        return "invalid configuration"
    if not org:
        return "401 no org id"
    if org != "payments":
        return f"data stored under tenant {org}, not payments"
    return "200 OK" if 320000 <= limit <= 1000000 else f"400 per-user series limit of {limit} exceeded (err-mimir-max-series-per-user)"


def mimir_push(state, args):
    result = _push(state)
    return ok(result) if result == "200 OK" else command_fail(result)


def _shared_default(state):
    cfg = load(state, "mimir.yaml")
    return check(_push(state) == "200 OK" and (cfg.get("limits") or {}).get("max_global_series_per_user") == 150000, "raise the limit for the payments tenant only")


dlab("prometheus", "prom-mimir-tenant-limits", "hard", "Payments Metrics Are Rejected by Mimir",
     ticket="The payments Prometheus sends 320000 series to the shared Mimir; nothing arrives. Other tenants keep the default limit.",
     symptom="Remote write carries no tenant id, and the default series limit is below what payments sends.",
     files={"series.txt": "payments: 320000 active series\n", "prometheus.yml": _RW_BAD, "mimir.yaml": _MIMIR_BAD},
     editable=("prometheus.yml", "mimir.yaml"), tools={"remote-write-test": mimir_push},
     tasks=[("Samples are sent as tenant payments", lambda s: check(_push(s) == "200 OK" or _push(s).startswith("400"), "no X-Scope-OrgID: payments header")),
            ("Mimir accepts them, with the higher limit for this tenant only", _shared_default)],
     fix=[wr("prometheus.yml", _RW_GOOD), wr("mimir.yaml", _MIMIR_GOOD), "remote-write-test"],
     partial=[[wr("prometheus.yml", _RW_GOOD)]],
     hints=["`remote-write-test` returns the status Mimir gives.", "Mimir is multi-tenant: the tenant travels in the X-Scope-OrgID header.",
            "Per-tenant limits go under overrides, by tenant id.", "Add the header payments and overrides.payments.max_global_series_per_user: 400000."],
     learn=["Mimir tenants and per-tenant limits"], change="config", limits="Mimir is modelled for the tenant header and the series limit only.")

# ------------------------------------------------------------------------------------------------ Prometheus: kube-state-metrics

_RULE_BAD = "groups:\n- name: k8s\n  rules:\n  - alert: DeploymentUnavailable\n    expr: kube_deployment_spec_replicas != kube_deployment_status_replicas\n    for: 0s\n"
_RULE_GOOD = "groups:\n- name: k8s\n  rules:\n  - alert: DeploymentUnavailable\n    expr: kube_deployment_spec_replicas != kube_deployment_status_replicas_available\n    for: 10m\n"


def _ksm(state) -> dict:
    try:
        rule = load(state, "rules.yml")["groups"][0]["rules"][0]
        expr, hold = re.sub(r"\s+", " ", rule["expr"].strip()), str(rule.get("for", "0s"))
    except (KeyError, TypeError, IndexError, AttributeError):
        return {}
    good = expr in ("kube_deployment_spec_replicas != kube_deployment_status_replicas_available",
                    "kube_deployment_spec_replicas > kube_deployment_status_replicas_available", "kube_deployment_status_replicas_unavailable > 0")
    return {"available": good, "hold": bool(re.fullmatch(r"([5-9]|1\d)m", hold))}


def ksm_rules(state, args):
    got = _ksm(state)
    if not got:
        return command_fail("rules.yml is not a rule file")
    fired = (["checkout (3 wanted, 0 available)"] if got["available"] else []) + (["search (rolling update, 90 seconds)"] if got["available"] and not got["hold"] else [])
    return ok("DeploymentUnavailable would fire for: " + (", ".join(fired) or "nothing"))


dlab("prometheus", "prom-kube-state-deployment-alert", "medium", "Checkout Had No Ready Pods and Nothing Alerted",
     ticket="All three checkout pods were crash looping for an hour without an alert.",
     symptom="The rule compares wanted replicas with replicas that merely exist, and would page during every rollout.",
     files={"metrics.txt": 'kube_deployment_spec_replicas{deployment="checkout"} 3\nkube_deployment_status_replicas{deployment="checkout"} 3\nkube_deployment_status_replicas_available{deployment="checkout"} 0\n', "rules.yml": _RULE_BAD},
     editable=("rules.yml",), tools={"rules-test": ksm_rules},
     tasks=[("The alert is based on available replicas", lambda s: check(_ksm(s).get("available"), "the expression still counts pods that are not ready")),
            ("A short rolling update does not page", lambda s: check(_ksm(s).get("available") and _ksm(s).get("hold"), "hold the condition between 5 and 19 minutes with `for`"))],
     fix=[wr("rules.yml", _RULE_GOOD), "rules-test"],
     partial=[["sed -i 's/status_replicas$/status_replicas_available/' /root/work/rules.yml"]],
     hints=["Read metrics.txt: which series shows the outage?", "kube-state-metrics exports replicas that exist and replicas that are available.",
            "Compare spec with available and require it to last.", "expr spec_replicas != status_replicas_available, for: 10m."],
     learn=["kube-state-metrics deployment series", "The for clause"], change="config", limits="rules-test recognises the usual forms of this expression; it is not a PromQL engine.")

# ------------------------------------------------------------------------------------------------ Prometheus: native histograms

_SCRAPE_BAD = "global:\n  scrape_interval: 30s\nscrape_configs:\n  - job_name: api\n    static_configs: [{targets: [api-prod-01:9100]}]\n"
_SCRAPE_GOOD = "global:\n  scrape_interval: 30s\n  scrape_protocols: [PrometheusProto, OpenMetricsText1.0.0]\nfeature_flags: [native-histograms]\nscrape_configs:\n  - job_name: api\n    static_configs: [{targets: [api-prod-01:9100]}]\n"
_QUERY_BAD = "histogram_quantile(0.99, sum by (le) (rate(http_request_duration_seconds_bucket[5m])))\n"
_QUERY_GOOD = "histogram_quantile(0.99, sum(rate(http_request_duration_seconds[5m])))\n"


def _native(state) -> bool:
    cfg = load(state, "prometheus.yml")
    return "native-histograms" in (cfg.get("feature_flags") or []) and "PrometheusProto" in ((cfg.get("global") or {}).get("scrape_protocols") or [])[:1]


def _native_query(state) -> bool:
    q = code(state, "p99.promql")
    return "histogram_quantile(0.99" in q and "_bucket" not in q and "le" not in re.findall(r"by \(([^)]*)\)", q) and "rate(http_request_duration_seconds[" in q


def promtool(state, args):
    if not _native(state):
        return command_fail("Empty query result: no native histogram samples were scraped (the target only sends them in the protobuf format)")
    if not _native_query(state):
        return command_fail("Empty query result: there are no _bucket series for a native histogram")
    return ok("{} 0.412")


dlab("prometheus", "prom-native-histograms", "medium", "The Latency Panel Is Empty After the API Switched to Native Histograms",
     ticket="The API team now exposes only a native histogram for request duration; the p99 panel went blank.",
     symptom="Prometheus neither scrapes native histograms nor queries them in their new shape.",
     files={"target.txt": "api-prod-01 exposes http_request_duration_seconds as a native histogram (no _bucket series). Prometheus 2.x with the feature off.\n",
            "prometheus.yml": _SCRAPE_BAD, "p99.promql": _QUERY_BAD},
     editable=("prometheus.yml", "p99.promql"), tools={"query-test": promtool},
     tasks=[("Native histograms are enabled and scraped over protobuf", lambda s: check(_native(s), "the feature flag and PrometheusProto scrape protocol are needed")),
            ("The p99 query reads the native histogram", lambda s: check(_native(s) and _native_query(s), "the query still uses _bucket and le"))],
     fix=[wr("prometheus.yml", _SCRAPE_GOOD), wr("p99.promql", _QUERY_GOOD), "query-test"],
     partial=[[wr("p99.promql", _QUERY_GOOD)]],
     hints=["`query-test` runs p99.promql. Compare the query with how a native histogram is stored.", "Native histograms are behind a feature flag in Prometheus 2.x and travel in protobuf.",
            "The query takes the histogram series itself: no _bucket and no le.", "feature_flags: [native-histograms], scrape_protocols PrometheusProto first, rate(http_request_duration_seconds[5m])."],
     learn=["Native histograms and their queries"], change="config", limits="The flag is written in the file here (a real server takes --enable-feature); only this query shape is evaluated.")

# ------------------------------------------------------------------------------------------------ PeopleSoft

_PS_LIMITS = "PeopleTools is modelled for this ticket: the command reads this definition file and reports what the run would do; no PeopleSoft database is involved."


def _ci(state):
    d = load(state, "ci_load.yaml")
    keys = (d.get("get_keys") or []) if isinstance(d, dict) else []
    return {"keys": keys == ["EMPLID"], "mode": d.get("interactive_mode") is False and d.get("mode") == "update",
            "save": d.get("save_per_row") is True and d.get("log_errors") is True}


def ci_run(state, args):
    got = _ci(state)
    if not got["keys"]:
        return command_fail("Error: Get() failed: GETKEY EMPLID is required, and nothing else")
    if not got["mode"]:
        return command_fail("Error: the component interface waits for a page: run non-interactive, in update mode")
    return ok("3 rows: 2 saved, 1 rejected and logged (invalid DEPTID)" if got["save"] else "3 rows: 0 saved (one bad row stopped the batch)")


def _all(getter, key, why):
    return lambda s: check(getter(s)[key], why)


dlab("peoplesoft", "psft-component-interface-load", "hard", "The Department Change Load Saves Nothing",
     ticket="HR's spreadsheet of department changes must load through the JOB_CI component interface.",
     symptom="The load uses the wrong keys, runs interactively in add mode and stops the whole batch on one bad row.",
     files={"rows.csv": "EMPLID,DEPTID\nKU0001,14000\nKU0002,99999\nKU0003,15000\n",
            "ci_load.yaml": "component_interface: JOB_CI\nget_keys: [NAME]\nmode: add\ninteractive_mode: true\nsave_per_row: false\nlog_errors: false\n"},
     editable=("ci_load.yaml",), tools={"ci-run": ci_run},
     tasks=[("Rows are found by EMPLID", _all(_ci, "keys", "get_keys must be [EMPLID]")),
            ("Existing jobs are updated without a page", _all(_ci, "mode", "use update mode with interactive_mode false")),
            ("A bad row is logged and the others are saved", _all(_ci, "save", "save each row and log errors"))],
     fix=[wr("ci_load.yaml", "component_interface: JOB_CI\nget_keys: [EMPLID]\nmode: update\ninteractive_mode: false\nsave_per_row: true\nlog_errors: true"), "ci-run ci_load.yaml"],
     partial=[["sed -i 's/get_keys: \\[NAME\\]/get_keys: [EMPLID]/' /root/work/ci_load.yaml"]],
     hints=["`ci-run ci_load.yaml` reports the first problem.", "A component interface is opened with the component's search keys.",
            "Updates of existing rows use Get, not Create, and a batch runs non-interactive.", "get_keys [EMPLID], mode update, interactive_mode false, save_per_row and log_errors true."],
     learn=["Component interface keys and modes"], change="database", apply="ci-run", limits=_PS_LIMITS)


def _bip(state):
    d = load(state, "report.yaml")
    d = d if isinstance(d, dict) else {}
    return {"source": d.get("data_source") == "PSQuery:HR_ACTIVE_EMPL", "template": d.get("template") == "empl_list.rtf" and d.get("template_active") is True,
            "output": d.get("output_formats") == ["PDF"] and d.get("burst_by") == "DEPTID"}


def bip_run(state, args):
    got = _bip(state)
    if not got["source"]:
        return command_fail("Error: the data source returns no XML")
    if not got["template"]:
        return command_fail("Error: no active template for this report definition")
    return ok("2 PDF files, one per department" if got["output"] else "1 spreadsheet with every department (wrong distribution)")


dlab("peoplesoft", "psft-bi-publisher-template", "medium", "The BI Publisher Employee Report Will Not Run",
     ticket="Managers must each get a PDF of their own department's employees from the query HR_ACTIVE_EMPL.",
     symptom="The report definition points at a missing query, its template is inactive and it does not burst.",
     files={"queries.txt": "HR_ACTIVE_EMPL (public)\n", "templates.txt": "empl_list.rtf uploaded\n",
            "report.yaml": "data_source: PSQuery:HR_EMPL_OLD\ntemplate: empl_list.rtf\ntemplate_active: false\noutput_formats: [XLSX]\nburst_by: \"\"\n"},
     editable=("report.yaml",), tools={"bip-run": bip_run},
     tasks=[("The report reads the HR_ACTIVE_EMPL query", _all(_bip, "source", "the data source is wrong")),
            ("The RTF template is active", _all(_bip, "template", "the template is not active")),
            ("One PDF per department", _all(_bip, "output", "burst by DEPTID and publish PDF only"))],
     fix=[wr("report.yaml", "data_source: PSQuery:HR_ACTIVE_EMPL\ntemplate: empl_list.rtf\ntemplate_active: true\noutput_formats: [PDF]\nburst_by: DEPTID"), "bip-run report.yaml"],
     partial=[["sed -i 's/HR_EMPL_OLD/HR_ACTIVE_EMPL/' /root/work/report.yaml"]],
     hints=["`bip-run report.yaml` shows what stops it.", "queries.txt and templates.txt list what exists.",
            "A report definition needs a data source, an active template and, for one file per group, a bursting field.",
            "PSQuery:HR_ACTIVE_EMPL, template_active true, output_formats [PDF], burst_by DEPTID."],
     learn=["BI Publisher report definitions and bursting"], change="config", limits=_PS_LIMITS)


def _es(state):
    d = load(state, "search.yaml")
    d = d if isinstance(d, dict) else {}
    return {"up": d.get("search_url") == "https://es-prod-01:9200", "deployed": d.get("definition_deployed") is True,
            "indexed": d.get("schedule_indexing") == "full" and d.get("callback_url_active") is True}


def es_test(state, args):
    got = _es(state)
    if not got["up"]:
        return command_fail("PTSF: cannot reach the search instance")
    if not got["deployed"]:
        return command_fail("PTSF: search definition HC_EMPL is not deployed")
    return ok("search 'Smith': 14 results" if got["indexed"] else "search 'Smith': 0 results (index empty or attachments not fetched)")


dlab("peoplesoft", "psft-search-elasticsearch-index", "medium", "Global Search Finds No Employees",
     ticket="After the Elasticsearch move to es-prod-01 (HTTPS, port 9200), Person search returns nothing.",
     symptom="The search instance still points at the old node and the definition was never deployed or indexed.",
     files={"instances.txt": "es-prod-01:9200 https (new); es-old-01:9200 http (retired)\n",
            "search.yaml": "search_url: http://es-old-01:9200\ndefinition_deployed: false\nschedule_indexing: incremental\ncallback_url_active: false\n"},
     editable=("search.yaml",), tools={"ptsf-test": es_test},
     tasks=[("PeopleSoft reaches the new search node over HTTPS", _all(_es, "up", "the search URL is wrong")),
            ("The HC_EMPL search definition is deployed", _all(_es, "deployed", "deploy the search definition")),
            ("A full index has been built with attachments fetched", _all(_es, "indexed", "run a full index with the callback URL active"))],
     fix=[wr("search.yaml", "search_url: https://es-prod-01:9200\ndefinition_deployed: true\nschedule_indexing: full\ncallback_url_active: true"), "ptsf-test search.yaml"],
     partial=[["sed -i 's#http://es-old-01:9200#https://es-prod-01:9200#' /root/work/search.yaml"]],
     hints=["`ptsf-test search.yaml` runs one search.", "instances.txt says which node is live. Point the search instance at the node that is marked live.",
            "Search needs three things: a reachable instance, a deployed definition and a built index.",
            "https://es-prod-01:9200, definition_deployed true, schedule_indexing full, callback_url_active true."],
     learn=["PeopleSoft Search Framework and Elasticsearch"], change="config", limits=_PS_LIMITS)


def _fluid(state):
    d = load(state, "tile.yaml")
    d = d if isinstance(d, dict) else {}
    return {"cref": d.get("fluid_mode") is True and d.get("homepage") == "Manager Self Service", "security": "HC_MANAGER" in (d.get("permission_lists") or []) and "ALLPANLS" not in (d.get("permission_lists") or []),
            "count": d.get("dynamic_data") == "PENDING_APPROVALS"}


def fluid_view(state, args):
    got = _fluid(state)
    if not got["security"]:
        return ok("manager1 homepage: (tile not shown: no access to its content reference)")
    if not got["cref"]:
        return ok("manager1 homepage Manager Self Service: tile missing")
    return ok("manager1 homepage: [Approvals] " + ("7 pending" if got["count"] else "(no count)"))


dlab("peoplesoft", "psft-fluid-tile-homepage", "easy", "Managers Do Not See the Approvals Tile",
     ticket="The Fluid Approvals tile should appear on the Manager Self Service homepage with its pending count, for role HC_MANAGER only.",
     symptom="The content reference is not Fluid, sits on the wrong homepage and has no permission list.",
     files={"roles.txt": "manager1 has permission list HC_MANAGER. ALLPANLS must not be granted to fix access.\n",
            "tile.yaml": "fluid_mode: false\nhomepage: Employee Self Service\npermission_lists: []\ndynamic_data: \"\"\n"},
     editable=("tile.yaml",), tools={"fluid-view": fluid_view},
     tasks=[("It is a Fluid tile on Manager Self Service", _all(_fluid, "cref", "fluid_mode and homepage are wrong")),
            ("Only the manager permission list grants it", _all(_fluid, "security", "add HC_MANAGER and nothing broader")),
            ("The tile shows the pending approval count", _all(_fluid, "count", "no dynamic data source"))],
     fix=[wr("tile.yaml", "fluid_mode: true\nhomepage: Manager Self Service\npermission_lists: [HC_MANAGER]\ndynamic_data: PENDING_APPROVALS"), "fluid-view manager1"],
     partial=[["sed -i 's/permission_lists: \\[\\]/permission_lists: [HC_MANAGER]/' /root/work/tile.yaml"]],
     hints=["`fluid-view manager1` shows the homepage.", "A tile is shown only to users whose permission lists reach its content reference.",
            "Fluid mode, the right homepage, security and a dynamic data source for the count.",
            "fluid_mode true, homepage Manager Self Service, permission_lists [HC_MANAGER], dynamic_data PENDING_APPROVALS."],
     learn=["Fluid tiles, homepages and security"], change="access", limits=_PS_LIMITS)

_DMS_BAD = "SET INPUT dept_old.dat;\nSET LOG dept.log;\nIMPORT *;\n"
_DMS_GOOD = "SET INPUT dept.dat;\nSET LOG dept.log;\nSET UPDATE_DUPS;\nIMPORT DEPT_TBL WHERE SETID = \"SHARE\";\n"


def _dms(state):
    s = code(state, "dept.dms")
    return {"file": bool(re.search(r"(?mi)^SET INPUT dept\.dat;$", s)), "scope": bool(re.search(r'(?mi)^IMPORT DEPT_TBL WHERE SETID = "SHARE";$', s)) and "REPLACE" not in s.upper(),
            "dups": bool(re.search(r"(?mi)^SET UPDATE_DUPS;$", s))}


def psdmtx(state, args):
    got = _dms(state)
    if not got["file"]:
        return command_fail("PSDMT: cannot open input file")
    if not got["scope"]:
        return command_fail("PSDMT: would import every record of the file, including SETID MASTR rows. Stopped by the migration check.")
    return ok("DEPT_TBL: 12 inserted, 3 updated" if got["dups"] else "DEPT_TBL: 12 inserted, 3 duplicates rejected")


dlab("peoplesoft", "psft-data-mover-script", "medium", "The Data Mover Script Would Overwrite Other SetIDs",
     ticket="Move the SHARE department rows from dept.dat into production, updating the three that already exist.",
     symptom="The script reads an old file, imports everything and rejects existing rows.",
     files={"files.txt": "dept.dat (today's export: DEPT_TBL, SETID SHARE and MASTR), dept_old.dat (last year)\n", "dept.dms": _DMS_BAD},
     editable=("dept.dms",), tools={"psdmtx": psdmtx},
     tasks=[("The script reads today's export", _all(_dms, "file", "wrong input file")),
            ("Only SHARE department rows are imported, without replacing the table", _all(_dms, "scope", "limit the import with a WHERE clause")),
            ("Existing rows are updated", _all(_dms, "dups", "duplicates are rejected"))],
     fix=[wr("dept.dms", _DMS_GOOD), "psdmtx dept.dms"],
     partial=[["sed -i 's/dept_old.dat/dept.dat/' /root/work/dept.dms"]],
     hints=["`psdmtx dept.dms` shows what the run would do.", "IMPORT * loads every record and row in the file.",
            "Name the record and restrict the rows; SET UPDATE_DUPS updates existing keys.",
            "SET INPUT dept.dat; SET UPDATE_DUPS; IMPORT DEPT_TBL WHERE SETID = \"SHARE\";"],
     learn=["Data Mover import scripts"], change="database", apply="psdmtx", limits=_PS_LIMITS)

# ------------------------------------------------------------------------------------------------ Nmap: fragmentation and IPv6 (isolated range)

_IDS_BAD = "sensor: ids-range-01\ndefrag: false\nrules:\n  - detect: tcp_syn_portscan\n    threshold: 10\n"
_IDS_GOOD = "sensor: ids-range-01\ndefrag: true\nrules:\n  - detect: tcp_syn_portscan\n    threshold: 10\n"


def _defrag(state) -> bool:
    return load(state, "ids.yaml").get("defrag") is True


def nmap_frag(state, args):
    if "10.99.0.10" not in args:
        return command_fail("nmap: only the range target 10.99.0.10 is reachable from this lab")
    frag = "-f" in args or "--mtu" in args
    seen = _defrag(state) or not frag
    runs(state).append(["scan", frag, seen])
    return ok(("PORT   STATE SERVICE\n22/tcp open  ssh\n80/tcp open  http\n" + ("(sent as 8 byte fragments)\n" if frag else "")) + f"ids-range-01: {'ALERT portscan' if seen else 'no alert'}")


def _frag_seen(state, seen: bool, why: str):
    return check(any(r == ["scan", True, seen] for r in runs(state)), why)


dlab("nmap", "nmap-fragmented-scan-detection", "medium", "Does the Range IDS See a Fragmented Scan?",
     ticket="The SOC asks you to verify, on the isolated range host 10.99.0.10 only, that its IDS detects a fragmented port scan (nmap -f).",
     symptom="The sensor does not reassemble IP fragments, so the scan raises no alert.",
     files={"scope.txt": "Authorised: 10.99.0.10 (isolated range). Nothing else.\n", "ids.yaml": _IDS_BAD}, editable=("ids.yaml",), tools={"nmap": nmap_frag},
     tasks=[("A fragmented scan showed the gap before the change", lambda s: _frag_seen(s, False, "run nmap -f -sS 10.99.0.10 with the sensor as it is")),
            ("The sensor reassembles fragments", lambda s: check(_defrag(s), "defrag is off")),
            ("A fragmented scan now raises the alert", lambda s: _frag_seen(s, True, "scan again with -f after the change"))],
     fix=["nmap -f -sS 10.99.0.10", "sed -i 's/defrag: false/defrag: true/' /root/work/ids.yaml", "nmap -f -sS 10.99.0.10"],
     partial=[["sed -i 's/defrag: false/defrag: true/' /root/work/ids.yaml"]],
     hints=["Scan the range host with -f and read the sensor line.", "-f splits the probe into small IP fragments.",
            "A sensor that inspects fragments one by one cannot see the TCP header; turn reassembly on.", "Set defrag: true in ids.yaml and rescan with -f."],
     learn=["IP fragmentation with nmap -f", "Verifying a detection control"], change="config", limits="nmap and the sensor are modelled for one isolated range address; no packets are sent.")

_FW6_BAD = "table ip filter {\n  chain input { policy drop; tcp dport { 22, 443 } accept; }\n}\ntable ip6 filter {\n  chain input { policy accept; }\n}\n"
_FW6_GOOD = _FW6_BAD.replace("chain input { policy accept; }", "chain input { policy drop; icmpv6 type { nd-neighbor-solicit, nd-neighbor-advert } accept; tcp dport { 22, 443 } accept; }")


def _six(state) -> dict:
    m = re.search(r"table ip6 filter \{(.*?)\n\}", code(state, "firewall.nft"), re.S)
    body = m[1] if m else ""
    ports = {int(p) for grp in re.findall(r"tcp dport \{?([^};]*)\}?[^;]*accept", body) for p in re.findall(r"\d+", grp)}
    drop = "policy drop" in body
    return {"open": sorted({22, 23, 443} & ports) if drop else [22, 23, 443], "nd": not drop or "nd-neighbor-solicit" in body}


def nmap_v6(state, args):
    if "fd00:99::10" not in args:
        return command_fail("nmap: the only IPv6 target in scope is fd00:99::10")
    if "-6" not in args:
        return command_fail("nmap: fd00:99::10 looks like an IPv6 target, but you did not use -6")
    got = _six(state)
    if not got["nd"]:
        return ok("Note: Host seems down (neighbour discovery gets no answer)")
    runs(state).append(["scan6", got["open"]])
    return ok("PORT    STATE\n" + "\n".join(f"{p}/tcp open" for p in got["open"]))


dlab("nmap", "nmap-ipv6-firewall-gap", "hard", "Telnet Is Closed on IPv4 and Open on IPv6",
     ticket="Audit of the isolated range host fd00:99::10: only 22 and 443 may answer, on IPv4 and IPv6 alike.",
     symptom="The ruleset filters IPv4 but accepts everything on IPv6.",
     files={"scope.txt": "Authorised: fd00:99::10 (isolated range). Telnet (23) listens on all addresses.\n", "firewall.nft": _FW6_BAD},
     editable=("firewall.nft",), tools={"nmap": nmap_v6},
     tasks=[("IPv6 drops by default and allows 22 and 443 only", lambda s: check(_six(s)["open"] == [22, 443], "ports open over IPv6: " + str(_six(s)["open"]))),
            ("Neighbour discovery still works", lambda s: check(_six(s)["open"] == [22, 443] and _six(s)["nd"], "without neighbour solicitation the host is unreachable")),
            ("An IPv6 scan after the change confirms it", lambda s: check(["scan6", [22, 443]] in runs(s), "scan with nmap -6 fd00:99::10"))],
     fix=["nmap -6 -sS fd00:99::10", wr("firewall.nft", _FW6_GOOD), "nmap -6 -sS fd00:99::10"],
     partial=[[wr("firewall.nft", _FW6_GOOD)], [wr("firewall.nft", _FW6_BAD.replace("chain input { policy accept; }", "chain input { policy drop; tcp dport { 22, 443 } accept; }")), "nmap -6 fd00:99::10"]],
     hints=["`nmap -6 -sS fd00:99::10` shows what IPv6 exposes.", "IPv4 rules do not apply to IPv6 traffic.",
            "Give the ip6 table a drop policy, and remember ICMPv6 neighbour discovery.",
            "In table ip6: policy drop; accept nd-neighbor-solicit and nd-neighbor-advert and tcp dport 22, 443."],
     learn=["Scanning over IPv6 with -6", "Filtering both address families"], change="firewall", limits="nmap and nftables are modelled for this ruleset and one isolated range address.")
