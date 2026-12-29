"""More lesson consoles: SQL servers and the engines behind the graded labs of the other technologies.

Same rule as lesson_consoles.py: the commands typed in the lesson terminal change a private engine session (or a private
database), and the lesson's checks read that state.  Where a product is normally driven from a web console, the terminal
command here stands in for the button of the same name and calls the same engine action.
"""
from __future__ import annotations

import json
import shlex
import sqlite3
from importlib import import_module

from common import sql_guard

from .lesson_consoles import Console, _shellish

_SQL_SECONDS = 3


def _words(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return []


def _pairs(words: list[str]) -> dict:
    return dict(w.split("=", 1) for w in words if "=" in w)


def _value(text: str):
    try:
        return json.loads(text)
    except ValueError:
        return text


def _rows(rows: list, columns: tuple) -> str:
    body = [[str(r.get(c, "")) for c in columns] for r in rows]
    widths = [max([len(c)] + [len(line[i]) for line in body]) for i, c in enumerate(columns)]
    return "\n".join("  ".join(v.ljust(w) for v, w in zip(line, widths)).rstrip() for line in [list(columns), *body])


def _answer(res: dict, text: str = "") -> tuple[str, int]:
    if res.get("ok"):
        return text or str(res.get("message") or "OK"), 0
    return str(res.get("error") or res.get("message") or "command failed"), 1


# --------------------------------------------------------------------------- SQL
class SqlConsole(Console):
    """A private in-memory database answering `sqlite3`, `mysql` or `psql`; the lesson's console "slug" picks the fixture."""

    dialect = "sqlite"
    programs = ("sqlite3",)
    usage = 'usage: sqlite3 lab.db "SQL"'

    def open(self):
        from apps.labs import sql_dialect

        from .lessons.sql_fixtures import FIXTURES

        self.sql = sql_dialect
        self.con = sqlite3.connect(":memory:", isolation_level=None, factory=sql_guard.GuardedConnection,
                                   check_same_thread=False)
        self.db = sql_dialect.Engine(self.con, self.dialect)
        for stmt in sql_dialect.split_statements(FIXTURES[self.slug], self.dialect):
            self.db.execute(stmt)
        self.db.lock()
        # The server's own schemas are attached by now.  Drop the connection's authorizer for a moment so that
        # sql_guard.confine can set its limits (the pragmas it uses are locked for learner SQL).
        sqlite3.Connection.set_authorizer(self.con, None)
        sql_guard.confine(self.con)

    def alive(self):
        return True

    def tasks(self):
        return []

    def _text(self, words: list[str]) -> str:
        if self.dialect == "mysql":
            return words[words.index("-e") + 1] if "-e" in words[:-1] else ""
        if self.dialect == "postgresql":
            return words[words.index("-c") + 1] if "-c" in words[:-1] else ""
        rest = [w for w in words[1:] if not w.startswith("-")]
        return rest[-1] if len(rest) > 1 else ""

    def run(self, command):
        text = self._text(_words(command))
        if not text:
            return self.usage, 2
        out = []
        try:
            with sql_guard.time_limit(self.con, _SQL_SECONDS):
                for stmt in self.sql.split_statements(text, self.dialect):
                    if self.dialect != "sqlite":
                        self.db.refresh_catalog()
                    res = self.db.execute(stmt)
                    if "columns" in res:
                        out.append(_rows([dict(zip(res["columns"], r)) for r in res["rows"][:200]], tuple(res["columns"])))
                    else:
                        out.append(res.get("message") or res.get("tag") or f"OK, {res.get('changes', 0)} row(s) changed")
        except self.sql.SqlError as exc:
            return "\n".join([*out, exc.message]), 1
        except (sqlite3.Error, MemoryError, ValueError) as exc:
            return "\n".join([*out, f"Error: {exc}"]), 1
        return "\n".join(out), 0

    def rows(self, query: str) -> list:
        """For task checks: read the database without going through the dialect; an unusable query reads as empty."""
        try:
            with sql_guard.time_limit(self.con, _SQL_SECONDS):
                return [tuple(r) for r in self.con.execute(query).fetchall()]
        except sqlite3.Error:
            return []


class MysqlConsole(SqlConsole):
    dialect, programs, usage = "mysql", ("mysql",), 'usage: mysql -e "SQL"'


class PostgresConsole(SqlConsole):
    dialect, programs, usage = "postgresql", ("psql",), 'usage: psql -c "SQL"'


# --------------------------------------------------------------------------- engines
class EngineConsole(Console):
    module = ""
    login: dict | None = {}

    def open(self):
        self.engine = import_module(f"apps.vmware_sim.{self.module}")
        self.engine.get_state(self.sid, self.slug)
        if self.login is not None:
            self.engine.apply_action(self.sid, "login", dict(self.login))

    def act(self, action: str, **payload) -> dict:
        return self.engine.apply_action(self.sid, action, payload)

    def tasks(self):
        return self.engine.lab_task_results(self.sid, self.slug)


class WindowsConsole(EngineConsole):
    """PowerShell on the lab's Windows estate; every command goes to it."""

    programs, module = None, "windows_engine"

    def run(self, command):
        return _shellish(self.engine.run_command(self.sid, command))


class OpenStackConsole(EngineConsole):
    programs, module = ("openstack", "ssh", "ping"), "openstack_engine"

    def run(self, command):
        res = self.engine.run_command(self.sid, command)
        self._finish_builds()
        return _shellish(res)

    def _finish_builds(self):
        """A lesson does not make the learner wait: transitions such as BUILD to ACTIVE are due at once."""
        entry = self.engine._load(self.sid)  # noqa: SLF001
        stack, seen = [entry["state"]], False
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                if isinstance(item.get("_transition"), dict):
                    item["_transition"]["started_ts"], seen = 0, True
                stack.extend(item.values())
            elif isinstance(item, list):
                stack.extend(item)
        if seen:
            self.engine._save(self.sid, entry)  # noqa: SLF001


class VMwareConsole(EngineConsole):
    programs, module = ("vc",), "engine"
    _VM = {"poweron": "power_on", "consolidate": "consolidate_snapshots"}

    def tasks(self):
        return self.engine.vmware_lab_task_results(self.sid, self.slug)

    def inventory(self) -> dict:
        return self.engine.get_state(self.sid, self.slug)["inventory"]

    def vm(self, name: str) -> dict:
        return next((v for v in self.inventory()["vms"] if v["name"] == name), {})

    def run(self, command):
        w = _words(command)[1:]
        if w == ["vm", "list"]:
            return _rows(self.inventory()["vms"], ("name", "power_state")), 0
        if w == ["host", "list"]:
            return _rows(self.inventory()["hosts"], ("name", "connection_state", "maintenance_mode")), 0
        if w == ["datastore", "list"]:
            return _rows(self.inventory()["datastores"], ("name", "capacity_gb", "free_gb")), 0
        if len(w) == 3 and w[:2] == ["host", "exit-maintenance"]:
            return _answer(self.act("exit_maintenance", host_name=w[2]))
        if len(w) == 3 and w[0] == "vm" and w[1] in self._VM:
            return _answer(self.act(self._VM[w[1]], vm_name=w[2]))
        if len(w) == 3 and w[:2] == ["vm", "show"]:
            vm = self.vm(w[2])
            if not vm:
                return f"vc: no VM named {w[2]}", 1
            keys = ("name", "power_state", "host_name", "host", "tools_status", "needs_consolidation", "snapshots")
            return json.dumps({k: vm[k] for k in keys if k in vm}, indent=2, default=str), 0
        if len(w) == 4 and w[:2] == ["vm", "snapshot-delete"]:
            ids = [s["id"] for s in self.vm(w[2]).get("snapshots") or []] if w[3] == "all" else [w[3]]
            res = {"ok": False, "error": f"vc: {w[2]} has no snapshots"}
            for snapshot in ids:
                res = self.act("delete_snapshot", vm_name=w[2], snapshot_id=snapshot)
            return _answer(res)
        return ("usage: vc vm list|show NAME|poweron NAME|consolidate NAME|snapshot-delete NAME ID|all; "
                "vc host list|exit-maintenance NAME; vc datastore list"), 2


class CommvaultConsole(EngineConsole):
    programs, module = ("cv",), "commvault_engine"

    def data(self) -> dict:
        return self.engine._load(self.sid)["state"]  # noqa: SLF001

    def points(self, client: str) -> list[dict]:
        rows = [p for p in self.data().get("recovery_points", []) if p.get("client") == client]
        return sorted(rows, key=lambda p: p.get("created_ts") or 0, reverse=True)

    def _wait(self):
        entry = self.engine._load(self.sid)  # noqa: SLF001
        state = entry["state"]
        self.engine._advance_jobs(state)  # noqa: SLF001
        for job in state["jobs"]:
            if job["status"] in ("pending", "running") and "started_ts" in job:
                job["started_ts"] -= 120
        self.engine._advance_jobs(state)  # noqa: SLF001
        self.engine._save(self.sid, entry)  # noqa: SLF001

    def run(self, command):
        w = _words(command)[1:]
        if w == ["clients"]:
            return _rows(self.data()["clients"], ("name", "status", "backup_health")), 0
        if w == ["jobs"]:
            self._wait()
            return _rows(self.data()["jobs"][-12:], ("id", "type", "client", "status", "verify_message")), 0
        if len(w) == 2 and w[0] == "points":
            rows = [dict(p, n=i + 1) for i, p in enumerate(self.points(w[1]))]
            return _rows(rows, ("n", "id", "created")), 0
        if len(w) == 2 and w[0] == "restart":
            return _answer(self.act("restart_client_services", client=w[1]))
        if len(w) == 3 and w[0] == "backup":
            res = self.act("run_backup", client=w[1], type=w[2])
            self._wait()
            return _answer(res)
        if len(w) == 4 and w[0] == "restore" and w[2] == "--point" and w[3].isdigit():
            points = self.points(w[1])
            if not 1 <= int(w[3]) <= len(points):
                return f"cv: {w[1]} has no recovery point number {w[3]}", 1
            res = self.act("run_restore", client=w[1], recovery_point=points[int(w[3]) - 1]["id"])
            self._wait()
            return _answer(res)
        return "usage: cv clients|jobs|points CLIENT|restart CLIENT|backup CLIENT Full|restore CLIENT --point N", 2


class PowerMaxConsole(EngineConsole):
    programs, module = ("pmax",), "dellemc_engine"

    def data(self) -> dict:
        return self.engine._load(self.sid)["state"]  # noqa: SLF001

    def run(self, command):
        w = _words(command)[1:]
        if w[:1] == ["show"] and len(w) == 2:
            table = self.data().get(w[1])
            if table is None:
                return "pmax: show masking_views|storage_groups|port_groups|ports|hosts|volumes", 1
            return json.dumps(table, indent=2, default=str)[:6000], 0
        if len(w) == 5 and w[0] == "create-view":
            return _answer(self.act("create_masking_view", name=w[1], storage_group=w[2], host=w[3], port_group=w[4]))
        if len(w) == 3 and w[0] == "port":
            return _answer(self.act("set_port_status", port=w[1], status=w[2]))
        if len(w) == 2 and w[0] == "rescan":
            return _answer(self.act("rescan_host", host=w[1]))
        return "usage: pmax show TABLE|create-view NAME SG HOST PG|port PORT online|rescan HOST", 2


class PeopleSoftConsole(EngineConsole):
    programs, module = ("psft",), "peoplesoft_engine"

    def run(self, command):
        w = _words(command)[1:]
        world = self.engine._ensure_session(self.sid, self.slug)["state"]["world"]  # noqa: SLF001
        if w == ["servers"]:
            res = self.act("view_servers")
            return _answer(res, _rows(self.engine.get_state(self.sid, self.slug)["ops"]["servers"], ("name", "status")))
        if w == ["requests"]:
            return _rows(world["process"]["runs"][:12], ("instance", "name", "process_name", "server", "status")), 0
        if len(w) == 4 and w[0] == "domain" and w[1] == "PRCS" and w[2] in ("start", "stop", "restart"):
            return _answer(self.act("domain_admin", domain=w[3], op=w[2]))
        return "usage: psft servers|requests|domain PRCS start|stop|restart DOMAIN", 2


class SocConsole(EngineConsole):
    programs, module, login = ("siem",), "soc_engine", {"user": "analyst"}

    def run(self, command):
        w = _words(command)[1:]
        if len(w) >= 2 and w[0] == "search":
            res = self.act("search_logs", query=" ".join(w[1:]))
            found = res.get("results") or []
            return _answer(res, f"{len(found)} events\n" + "\n".join(json.dumps(r, default=str) for r in found[:25]))
        if len(w) == 5 and w[0] == "triage":
            return _answer(self.act("set_disposition", alert_id=w[1], disposition=w[2], attack_type=w[3],
                                    evidence=w[4].split(",")))
        if len(w) == 2 and w[0] == "block":
            return _answer(self.act("block_ip", ip=w[1]))
        if len(w) == 4 and w[0] == "close":
            return _answer(self.act("close_incident", alert_id=w[1], resolution=w[2], summary=w[3]))
        return ('usage: siem search QUERY|triage ALERT DISPOSITION ATTACK EVIDENCE_IDS|block IP|'
                'close ALERT RESOLUTION "SUMMARY"'), 2


class NmapConsole(EngineConsole):
    programs, module, login, keeps_sudo = ("nmap", "finding"), "nmap_engine", None, True

    def run(self, command):
        words = _words(command)
        if words[:1] == ["finding"] or words[:2] == ["sudo", "finding"]:
            data = _pairs(words)
            port = int(data["port"]) if data.get("port", "").isdigit() else None
            return _answer(self.act("record_finding", host=data.get("host", ""), port=port, proto=data.get("proto", "tcp"),
                                    state=data.get("state"), service=data.get("service", ""), risk=data.get("risk", "")))
        res = self.act("scan", command=command)
        return _answer(res, str((res.get("scan") or {}).get("output") or ""))


class WiresharkConsole(EngineConsole):
    programs, module, login = ("ws",), "wireshark_engine", None

    def run(self, command):
        w = _words(command)[1:]
        if w[:1] == ["show"]:
            view = self.engine.get_state(self.sid, self.slug)
            rows = (view.get("inventory") or view).get("packets") or []
            columns = tuple(k for k in (rows[0] if rows else {}) if k not in ("l4", "l4_stream", "cap_len", "length"))
            return (_rows(rows[:40], columns), 0) if rows else ("no packets", 0)
        if len(w) >= 1 and w[0] == "filter":
            return _answer(self.act("set_display_filter", filter=" ".join(w[1:])))
        if len(w) == 2 and w[0] == "select" and w[1].isdigit():
            return _answer(self.act("select_packet", packet_no=int(w[1])))
        if len(w) >= 2 and w[0] == "finding":
            for key, value in _pairs(w[1:]).items():
                res = self.act("record_finding", id=key, value=_value(value))
                if not res.get("ok"):
                    return _answer(res)
            return "recorded", 0
        return "usage: ws show|filter EXPRESSION|select FRAME|finding name=value ...", 2


# --------------------------------------------------------------------------- engines with editable files
class _FileConsole(EngineConsole):
    """The engine's files are mirrored onto the lesson machine, so they are read and edited with the normal tools."""

    root = ""
    login: dict | None = None

    def open(self):
        super().open()
        self.before_shell()

    def files(self) -> dict:
        raise NotImplementedError

    def save(self, name: str, content: str) -> None:
        raise NotImplementedError

    def before_shell(self):
        from apps.labs.provisioner.simulation.linux_labs import mkdir, mkfile

        state = self.env.state
        self._seen = {}
        for name, content in self.files().items():
            path = f"{self.root}/{name.lstrip('/')}"
            mkdir(state, path.rsplit("/", 1)[0] or "/")
            mkfile(state, path, content)
            self._seen[name] = content

    def after_shell(self):
        for name, before in list(self._seen.items()):
            node = self.env.state.vfs.get(f"{self.root}/{name.lstrip('/')}")
            if node is not None and (node.get("content") or "") != before:
                self.save(name, node.get("content") or "")
                self._seen[name] = node.get("content") or ""


class MonitoringConsole(_FileConsole):
    """Prometheus, Alertmanager and Grafana: `prom ...` and `grafana ...`; the configuration files live in /etc."""

    programs, module = ("prom", "grafana"), "monitoring_engine"

    def mon(self) -> dict:
        return self.engine._load_session(self.sid)["state"]["mon"]  # noqa: SLF001

    def files(self):
        return dict(self.mon()["files"])

    def save(self, name, content):
        self.act("mon_file_save", path=name, text=content)

    def _object(self, kind: str, key: str):
        graf = self.mon()["grafana"]
        if kind == "policy":
            return graf["policy"]
        table = {"datasource": "datasources", "dashboard": "dashboards", "alert_rule": "alert_rules"}.get(kind)
        return next((x for x in graf.get(table, []) if x.get("uid") == key), None) if table else None

    def run(self, command):
        words = _words(command)
        program, w = words[0], words[1:]
        if program == "grafana":
            if len(w) == 5 and w[0] == "replace":
                obj = self._object(w[1], w[2])
                if obj is None or w[3] not in json.dumps(obj):
                    return "grafana: no such object, or the text is not in it", 1
                return _answer(self.act("mon_graf_save", kind=w[1], json=json.dumps(obj).replace(w[3], w[4])))
            if len(w) >= 2 and w[0] in ("get", "set"):
                obj = self._object(w[1], w[2] if len(w) > 2 else "")
                if obj is None:
                    return "grafana: no such object (kinds: datasource, dashboard, alert_rule; give its uid)", 1
                obj = json.loads(json.dumps(obj))
                if w[0] == "get":
                    return json.dumps(obj, indent=2), 0
                for path, raw in _pairs(w[3:]).items():
                    *parents, leaf = path.split(".")
                    target = obj
                    try:
                        for part in parents:
                            target = target[int(part)] if isinstance(target, list) else target.setdefault(part, {})
                        if isinstance(target, list):
                            target[int(leaf)] = _value(raw)
                        else:
                            target[leaf] = _value(raw)
                    except (IndexError, ValueError, TypeError, AttributeError):
                        return f"grafana: cannot set {path}", 1
                return _answer(self.act("mon_graf_save", kind=w[1], json=json.dumps(obj)))
            return "usage: grafana get KIND UID | set KIND UID field=value ... | replace KIND UID OLD NEW", 2
        if w == ["reload"]:
            return _answer(self.act("mon_prom_reload"))
        if w == ["reload-am"]:
            return _answer(self.act("mon_am_reload"))
        if len(w) == 2 and w[0] == "wait" and w[1].isdigit():
            return _answer(self.act("mon_advance", minutes=min(int(w[1]), 60)))
        if w in (["targets"], ["alerts"]):
            res = self.act("prometheus_http", path=f"/api/v1/{w[0]}")
            return json.dumps(res.get("body", {}).get("data", {}), indent=2)[:5000], 0 if res.get("ok") else 1
        if len(w) == 2 and w[0] == "query":
            res = self.act("query", expr=w[1])
            result = res.get("result") or {}
            return json.dumps(result.get("data", result), indent=2)[:4000], 0 if result.get("status") == "success" else 1
        return "usage: prom targets|alerts|query 'EXPR'|reload|reload-am|wait MINUTES", 2


class _YamlConsole(_FileConsole):
    def files(self):
        view = self.engine.get_state(self.sid, self.slug)
        return {f["name"]: f["content"] for f in view["files"] if f.get("editable")}

    def save(self, name, content):
        self.act("edit_file", file=name, content=content)

    def run(self, command):
        self.act("run_command", command=command)
        last = self.engine._ensure(self.sid)["cmdlog"][-1]  # noqa: SLF001
        self.before_shell()
        return str(last.get("out") or ""), 0 if last.get("ok") else 1


class MeshConsole(_YamlConsole):
    programs, module, root = ("kubectl", "istioctl"), "mesh_engine", "/root/mesh"


class OtelConsole(_YamlConsole):
    programs, module, root = ("kubectl", "otelcol", "backend"), "otel_engine", "/root/otel"


class CicdConsole(_FileConsole):
    """A Git repository with its pipeline: saving a file commits it to main, which runs whatever is triggered by it."""

    programs, module, root = ("pipeline", "argocd", "kubectl"), "cicd_engine", "/root/repo"

    def data(self) -> dict:
        return self.engine._load(self.sid)["state"]  # noqa: SLF001

    def files(self):
        from apps.vmware_sim import cicd_repo

        return dict(cicd_repo.files_at(self.data()["repo"], "main"))

    def save(self, name, content):
        self.act("save_file", path=name, content=content, branch="main", message="lesson change")

    def run(self, command):
        w = _words(command)
        if w == ["pipeline", "runs"]:
            rows = self.data().get("runs", [])
            return _rows(rows[:10], ("path", "status", "conclusion")), 0
        if w[:2] == ["pipeline", "log"] and len(w) == 3:
            run = next((r for r in self.data().get("runs", []) if r["path"].endswith(w[2])), None)
            if run is None:
                return f"pipeline: no run of {w[2]}", 1
            return "\n".join(str(line) for j in run["jobs"] for s in j["steps"] for line in s["lines"])[-6000:], 0
        if w[:2] == ["argocd", "history"] and len(w) == 3:
            app = (self.data().get("argo") or {}).get("apps", {}).get(w[2])
            if app is None:
                return f"argocd: no application {w[2]}", 1
            return json.dumps(app.get("history", [])[:3], indent=2, default=str)[:4000], 0
        if w[:2] == ["argocd", "app"] and len(w) == 4 and w[2] in ("diff", "sync"):
            res = self.act(f"argo_{w[2]}", name=w[3])
            self.before_shell()
            if w[2] == "sync":
                return _answer(res)
            app = (self.data().get("argo") or {}).get("apps", {}).get(w[3]) or {}
            changed = [f"===== {r.get('kind')}/{r.get('name')} =====\n{r['diff']}"
                       for r in (app.get("status") or {}).get("resources") or [] if r.get("diff")]
            return _answer(res, "\n".join(changed) or "no differences")
        if w[:3] == ["kubectl", "rollout", "restart"] and len(w) >= 4:
            name = w[3].split("/")[-1]
            namespace = w[w.index("-n") + 1] if "-n" in w[:-1] else "default"
            return _answer(self.act("rollout_restart", namespace=namespace, name=name))
        return "usage: pipeline runs|log WORKFLOW.yml; argocd history APP|app diff APP|app sync APP; kubectl rollout restart deployment/NAME -n NS", 2


CONSOLES: dict[str, type[Console]] = {
    "sqlite": SqlConsole, "mysql": MysqlConsole, "postgresql": PostgresConsole, "windows": WindowsConsole,
    "openstack": OpenStackConsole, "vmware": VMwareConsole, "commvault": CommvaultConsole, "powermax": PowerMaxConsole,
    "peoplesoft": PeopleSoftConsole, "soc": SocConsole, "nmap": NmapConsole, "wireshark": WiresharkConsole,
    "monitoring": MonitoringConsole, "mesh": MeshConsole, "otel": OtelConsole, "cicd": CicdConsole,
}
