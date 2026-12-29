"""Probes: do something in an application lab, then look for every consequence the real system would show.

Each test is an action through the terminal or a console followed by observations elsewhere. The findings behind them are
listed in docs/REALISM-APPS.md.
"""
import json
import uuid

from django.test import SimpleTestCase, TestCase, override_settings

from apps.labs.provisioner.simulation.py_labs import can_run_python
from apps.labs.provisioner.simulation.sim_persistence import restore_engine, snapshot_engine
from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine
from apps.vmware_sim import awx_engine, datascience_engine, monitoring_engine, peoplesoft_engine
from apps.vmware_sim.aiml_v2_facades import apply_v2_action, seed_v2


class TerminalCase(TestCase):
    slug, kind = "academy-mysql-001-learn-indexes", "database"

    def setUp(self):
        self.engine = UnifiedSimulationEngine(scenario_slug=self.slug, simulation_type=self.kind)
        self.shell = self.engine.shell

    def run_line(self, line: str, code: int = 0) -> str:
        out = str(self.shell.run(line))
        self.assertEqual(self.shell.state.last_exit_code, code, f"{line!r}: {out}")
        return out


class MySqlTerminalProbes(TerminalCase):
    def start(self):
        self.run_line("systemctl start mysqld")
        self.run_line("mysql -e 'CREATE DATABASE shop'")
        self.run_line("mysql shop -e 'CREATE TABLE t(id int primary key, name varchar(20)); INSERT INTO t VALUES (1,\"a\"),(2,\"b\")'")

    def test_a_stopped_server_refuses_every_client(self):
        for line in ("mysql -e 'SELECT 1'", "mysqldump shop", "mysql"):
            self.assertIn("ERROR 2002", self.run_line(line, 1))
        self.assertIn("connect to server failed", self.shell.run("mysqladmin ping"))

    def test_inserted_rows_are_seen_by_every_query_and_by_the_backup(self):
        self.start()
        self.assertIn(" 2 |", self.run_line("mysql shop -e 'SELECT COUNT(*) FROM t'"))
        self.assertIn("t", self.run_line("mysql shop -e 'SHOW TABLES'"))
        self.assertIn("shop", self.run_line("mysql -e 'SHOW DATABASES'"))
        self.run_line("mysqldump shop > /root/shop.sql")
        self.assertIn("INSERT INTO `t` VALUES (2, 'b')", self.run_line("cat /root/shop.sql"))
        self.run_line("mysql shop -e 'DELETE FROM t'")
        self.assertIn("Empty set", self.run_line("mysql shop -e 'SELECT * FROM t'"))
        self.run_line("mysql shop < /root/shop.sql")
        self.assertEqual(self.run_line("mysql -N -B shop -e 'SELECT name FROM t ORDER BY id'"), "a\nb")

    def test_errors_are_the_servers_own(self):
        self.start()
        self.assertIn("ERROR 1146", self.run_line("mysql shop -e 'SELECT * FROM nope'", 1))
        self.assertIn("ERROR 1049", self.run_line("mysql nope -e 'SELECT 1'", 1))
        self.assertIn("ERROR 1062", self.run_line("mysql shop -e 'INSERT INTO t VALUES (1,\"x\")'", 1))
        self.assertIn("ERROR 1046", self.run_line("mysql -e 'CREATE TABLE u(a int)'", 1))
        self.run_line("mysql -e 'DROP DATABASE shop'")
        self.assertIn("ERROR 1049", self.run_line("mysql shop -e 'SELECT 1'", 1))

    def test_the_interactive_prompt_runs_sql_and_keeps_a_transaction_private(self):
        self.start()
        self.run_line("mysql shop")
        self.assertEqual(self.shell.prompt, "mysql> ")
        self.run_line("SELECT COUNT(*)")
        self.assertEqual(self.shell.prompt, "    -> ")
        self.assertIn(" 2 |", self.run_line("FROM t;"))
        self.run_line("BEGIN;")
        self.run_line("DELETE FROM t;")
        self.assertIn("Empty set", self.run_line("SELECT * FROM t;"))
        self.run_line("ROLLBACK;")
        self.assertIn(" 2 |", self.run_line("SELECT COUNT(*) FROM t;"))
        self.run_line("exit")
        self.assertIn("$", self.shell.prompt + "$")
        self.assertIn("/root", self.run_line("pwd"))

    def test_data_survives_a_reload(self):
        self.start()
        fresh = restore_engine(json.loads(json.dumps(snapshot_engine(self.engine))))
        self.assertIn(" 2 |", str(fresh.shell.run("mysql shop -e 'SELECT COUNT(*) FROM t'")))


class PostgresTerminalProbes(TerminalCase):
    slug = "academy-postgresql-001-learn-roles"

    def test_psql_really_creates_queries_dumps_and_needs_a_running_server(self):
        self.assertIn("connection to server", self.run_line("psql -c 'select 1'", 2))
        self.assertIn("no response", self.run_line("pg_isready", 2))
        self.run_line("systemctl start postgresql")
        self.assertIn("accepting connections", self.run_line("pg_isready"))
        self.run_line("createdb shop")
        self.assertIn("CREATE TABLE", self.run_line("psql -d shop -c 'CREATE TABLE x(id serial primary key, n text)'"))
        self.assertIn("INSERT 0 2", self.run_line("psql -d shop -c \"INSERT INTO x(n) VALUES ('a'),('b')\""))
        self.assertIn("(2 rows)", self.run_line("psql shop -c 'SELECT * FROM x'"))
        self.assertIn("x", self.run_line("psql shop -c '\\dt'"))
        self.assertIn("shop", self.run_line("psql -l"))
        self.assertIn("'b'", self.run_line("pg_dump shop"))
        self.assertIn("does not exist", self.run_line("psql shop -c 'SELECT * FROM nope'", 1))
        self.run_line("dropdb shop")
        self.assertIn("does not exist", self.run_line("psql shop -c 'select 1'", 2))


class SqliteTerminalProbes(TerminalCase):
    def test_the_database_is_a_file(self):
        self.run_line("sqlite3 app.db 'create table a(x); insert into a values (1),(2)'")
        self.assertIn("app.db", self.run_line("ls"))
        self.assertEqual(self.run_line("sqlite3 app.db 'select sum(x) from a'"), "3")
        self.run_line("cp app.db backup.db")
        self.run_line("rm app.db")
        self.assertIn("no such table", self.run_line("sqlite3 app.db 'select * from a'", 1))
        self.assertEqual(self.run_line("sqlite3 backup.db .tables"), "a")


@override_settings(LEARNER_CODE_SANDBOX=True)
class PythonTerminalProbes(TerminalCase):
    slug, kind = "academy-python-002-build-files", "python"

    def setUp(self):
        super().setUp()
        if not can_run_python():
            self.skipTest("no sandbox for running learner Python on this machine")

    def test_what_a_script_writes_is_on_the_machine_and_local_modules_import(self):
        self.run_line("python3 -c \"open('out.txt','w').write('hi')\"")
        self.assertEqual(self.run_line("cat out.txt"), "hi")
        self.run_line("echo 'X = 5' > mod.py")
        self.run_line("echo 'import mod; print(mod.X)' > main.py")
        self.assertEqual(self.run_line("python3 main.py"), "5")
        self.run_line("echo 'X = 7' > mod.py")
        self.assertEqual(self.run_line("python3 main.py"), "7")
        self.run_line("python3 -c \"import os; os.remove('out.txt')\"")
        self.assertIn("No such file", self.run_line("cat out.txt", 1))

    def test_a_failing_unit_test_fails_the_command(self):
        self.run_line("printf 'import unittest\\nclass T(unittest.TestCase):\\n    def test_a(self):\\n        self.assertEqual(1, 2)\\n' > test_a.py")
        self.assertIn("FAILED", self.run_line("python3 -m unittest", 1))


class CurlProbes(TerminalCase):
    slug, kind = "academy-nodejs-001-learn-express", "nodejs"

    def test_a_port_nothing_listens_on_is_refused(self):
        self.run_line("dnf install -y nginx")
        self.run_line("systemctl start nginx")
        self.run_line("firewall-cmd --add-service=http")
        self.assertIn("nginx", self.run_line("curl localhost"))
        self.assertIn("Connection refused", self.run_line("curl localhost:3000", 7))


class MonitoringProbes(TestCase):
    def setUp(self):
        self.sid = str(uuid.uuid4())
        monitoring_engine.get_state(self.sid, "grafana-dashboard-no-data")

    def act(self, action, **payload):
        return monitoring_engine.apply_action(self.sid, action, payload)

    def test_a_datasource_that_cannot_be_reached_says_so(self):
        added = self.act("add_datasource", name="bogus", url="http://nowhere.invalid:1")
        self.assertEqual(added["datasource"]["status"], "error")
        self.assertFalse(self.act("test_datasource", uid="bogus")["ok"])

    def test_an_unreachable_target_is_down_in_targets_and_in_up(self):
        self.assertEqual(self.act("add_scrape_target", job="x", url="http://ghost:9999/metrics")["target"]["health"], "down")
        self.act("reload_config")
        rows = self.act("query", expr='up{job="x"}')["result"]["data"]["result"]
        self.assertEqual([r["value"][1] for r in rows], ["0"])

    def test_bad_promql_is_refused_and_an_absent_metric_is_empty(self):
        self.assertFalse(self.act("add_alert_rule", name="B", expr="up{{{")["ok"])
        self.assertEqual(self.act("add_alert_rule", name="A", expr="nonsense_metric > 0")["rule"]["state"], "inactive")
        self.assertEqual(self.act("query", expr="nonsense_metric")["result"]["data"]["result"], [])


class PeopleSoftProbes(TestCase):
    def test_disabled_and_unknown_operators_cannot_sign_in(self):
        sid = str(uuid.uuid4())
        peoplesoft_engine.get_state(sid, "academy-peoplesoft-001-learn-pia-navigation")

        def act(action, **payload):
            return peoplesoft_engine.apply_action(sid, action, payload)

        self.assertFalse(act("login", oprid="NOBODY")["ok"])
        self.assertTrue(act("login", oprid="PS")["ok"])
        self.assertTrue(act("disable_user", user="PS")["ok"])
        self.assertFalse(act("login", oprid="PS")["ok"])


class DataScienceProbes(TestCase):
    def test_an_unknown_cleaning_step_is_not_reported_as_applied(self):
        sid = str(uuid.uuid4())
        datascience_engine.get_state(sid, "academy-data-science-001-learn-cleaning")
        self.assertFalse(datascience_engine.apply_action(sid, "add_clean_step", {"op": "zzz"})["ok"])
        self.assertFalse(datascience_engine.apply_action(sid, "add_clean_step", {"op": "drop_nulls", "column": "zzz"})["ok"])


class GitOpsTerminalProbes(TerminalCase):
    slug, kind = "academy-python-002-build-files", "python"

    def test_syncing_an_application_that_does_not_exist_fails(self):
        self.assertIn("not found", self.run_line("argocd app sync nothing", 1))
        self.run_line("flux reconcile kustomization apps", 1)


class PipelineProbes(TestCase):
    def test_code_that_does_not_parse_fails_the_test_job_and_blocks_publish(self):
        from apps.vmware_sim import secops_engine

        sid = str(uuid.uuid4())
        secops_engine.get_state(sid, "dso-sast-gate-seeded-finding")
        run = lambda: secops_engine.apply_action(sid, "run", {"command": "ci run"})  # noqa: E731
        secops_engine.apply_action(sid, "save_files", {"files": {"src/app.py": "def broken(:\n"}})
        out = run()
        self.assertNotEqual(out["rc"], 0, out)
        self.assertIn("ERROR collecting src/app.py", out["output"])
        self.assertIn("publish: skipped", out["output"])


class PackageStandInProbes(TerminalCase):
    """The `requests` package of the Python labs answers only for hosts the lab world serves."""
    slug, kind = "sim-python-pip-missing", "python"

    def setUp(self):
        super().setUp()
        if not can_run_python():
            self.skipTest("no sandbox for running learner Python on this machine")

    def test_requests_resolves_only_what_exists_and_agrees_with_curl(self):
        from apps.labs.provisioner.simulation.py_labs import run_python

        script = (
            "import requests\n"
            "print(requests.get('http://inventory.local/health').json()['status'])\n"
            "print(requests.get('http://inventory.local/nope').status_code)\n"
            "for url in ('http://no-such-host.example/', 'http://inventory.local:8443/', 'http://localhost:5000/'):\n"
            "    try:\n        requests.get(url)\n        print('answered', url)\n"
            "    except requests.exceptions.ConnectionError:\n        print('refused')\n"
        )
        rc, out, err, _ = run_python({}, script, {"requests"})
        self.assertEqual((rc, out.split()), (0, ["ok", "404", "refused", "refused", "refused"]), err)
        self.assertIn('"status": "ok"', self.run_line("curl -s http://inventory.local/health"))


class PageSourceProbes(TestCase):
    def test_a_rule_or_element_inside_a_comment_does_not_count(self):
        from apps.labs.code_exec import compose_user_code_from_files

        source = compose_user_code_from_files(
            {"index.html": "<p>x</p><!-- <main></main> -->", "styles.css": "p{}/* .card{display:grid} */ /* open",
             "solution.js": ""}, "solution.js")
        self.assertNotIn("<main>", source)
        self.assertNotIn("grid", source)
        self.assertNotIn("open", source)


class AwxConsoleProbes(TestCase):
    def setUp(self):
        self.sid = str(uuid.uuid4())
        awx_engine.get_state(self.sid, "ans-awx-notification-on-failure")
        self.act("login")

    def act(self, action, **payload):
        return awx_engine.apply_action(self.sid, action, payload)

    def view(self):
        return awx_engine.get_state(self.sid, "ans-awx-notification-on-failure")["inventory"]

    def test_a_schedule_runs_when_its_time_comes(self):
        template = self.view()["job_templates"][0]["name"]
        jobs = len(self.view().get("jobs") or [])
        self.assertTrue(self.act("create_schedule", name="nightly", template=template)["ok"])
        self.assertTrue(self.act("clock_advance", hours=48)["ok"])
        self.assertGreater(len(self.view().get("jobs") or []), jobs)
        self.assertFalse(self.act("create_schedule", name="bad", template="no such template")["ok"])

    def test_nothing_is_cancelled_or_toggled_that_does_not_exist(self):
        self.assertFalse(self.act("cancel_job", job_id=987654)["ok"])
        self.assertFalse(self.act("toggle_schedule", schedule_id=987654)["ok"])
        self.assertFalse(self.act("attach_credential")["ok"])


class MlRegistryProbes(TestCase):
    def test_a_run_or_experiment_that_does_not_exist_is_refused(self):
        state = seed_v2()
        self.assertFalse(apply_v2_action(state, "log_run", {"experiment_id": "nope"})["ok"])
        self.assertFalse(apply_v2_action(state, "register_model", {"name": "m", "run_id": "run_nope"})["ok"])


class PromptLabProbes(SimpleTestCase):
    def test_pasting_the_exercise_back_is_not_a_prompt(self):
        from pathlib import Path

        import yaml

        from apps.labs.prompt_eval import evaluate_course

        passed, total = [], 0
        for yml in sorted((Path(__file__).resolve().parents[2] / "scenarios").glob("*/*/scenario.yaml")):
            data = yaml.safe_load(yml.read_text(encoding="utf-8")) or {}
            config = (data.get("coding_spec") or {}).get("prompt_config") or {}
            exercises = config.get("exercises") or []
            if not exercises:
                continue
            total += 1
            for field, suffix in (("goal", ""), ("goal", " please do this now"), ("title", ""), ("starter", "")):
                got = evaluate_course(config, {e["id"]: e.get(field, "") + suffix for e in exercises})
                if got["all_passed"]:
                    passed.append((data["slug"], field + suffix))
        self.assertGreater(total, 100)
        self.assertEqual(passed, [])
