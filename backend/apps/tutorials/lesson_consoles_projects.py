"""Consoles of the end-to-end projects: several technologies in one environment.

The other lesson consoles each get a private engine session. A project needs what happens in one technology to reach
the others, so every console here uses the same session id, and the lesson machine carries it too: a disk added in
vSphere appears in the guest, a failed floor server takes its Kubernetes node and scrape target down, Terraform and the
AWS CLI see the same account, and Commvault protects the same virtual machines (docs/INTEGRATION.md).

Change control is the incident desk's own: `chg` judges a request with the CAB rules of apps.itsm.change and publishes
the same gate the graded labs use, so engines and consoles refuse a change-controlled action until it is approved.
"""
from __future__ import annotations

import json
import uuid
from types import SimpleNamespace

from django.core.cache import cache

from apps.itsm import change as itsm_change
from apps.labs.provisioner.simulation import company_env, server_identity, sim_store

from .lesson_consoles import AwsConsole, Console, TerraformConsole
from .lesson_consoles_more import CommvaultConsole, EngineConsole, MonitoringConsole, _answer, _pairs, _rows, _words
from .lesson_consoles_tracks import VsphereConsole


class _Shared:
    """Join the project's environment instead of opening a private one."""

    engine_name = ""

    def __init__(self, env, slug: str):
        env_id = getattr(env, "env_id", None)
        if env_id is None:
            env_id = env.env_id = str(uuid.uuid4())
            env.state.session_id = env_id
            # The machine the learner is on is this environment's own server: without this, the first machine a
            # console mentions would be taken for it and powering that one off would close the terminal.
            host = env.lesson.hostname
            server_identity.upsert_server(env_id, {"id": host, "hostname": host, "power": "on",
                                                   "tags": {"role": "primary"}}, source="lesson")
        self.env, self.slug, self.sid = env, slug, env_id
        self.open()

    def alive(self) -> bool:
        return sim_store.load(self.sid, self.engine_name) is not None

    def refusal(self, action: str) -> tuple[str, int] | None:
        """The change gate for `action`, or None when an approved change in implementation covers it."""
        if itsm_change.blocked(self.sid, action) is None:
            return None
        return (f"Change control: no approved change covers '{action}'. Raise one with `chg raise`, "
                "then `chg start NUMBER`."), 1


class ChangeConsole(_Shared, Console):
    """`chg list|show N|raise field=value ...|start N|close N 'what you checked'`."""

    programs = ("chg",)

    def open(self):
        self.records: list[dict] = []
        self._publish()

    def alive(self) -> bool:
        return cache.get(itsm_change._gate_key(self.sid)) is not None  # noqa: SLF001

    def tasks(self):
        return []

    def approved(self) -> set:
        return {a for r in self.records if r["stage"] == itsm_change.STAGE_IMPLEMENT for a in r["actions"]}

    def _publish(self):
        cache.set(itsm_change._gate_key(self.sid),  # noqa: SLF001
                  {"required": list(itsm_change.ACTIONS), "approved": sorted(self.approved()), "number": "the project"},
                  itsm_change.GATE_TTL)

    def run(self, command):
        w = _words(command)[1:]
        if w == ["list"]:
            return _rows(self.records, ("number", "stage", "actions")) if self.records else "no changes", 0
        if w[:1] == ["raise"]:
            payload = dict(_pairs(w[1:]))
            payload["actions"] = [a for a in str(payload.get("actions", "")).split(",") if a]
            for short, long in (("plan", "implementation_plan"), ("backout", "backout_plan"), ("verify", "verification_plan")):
                payload[long] = payload.pop(short, "")
            info = itsm_change._clean(payload)  # noqa: SLF001
            approved, problems, risk = itsm_change.cab_review(SimpleNamespace(priority=None), info)
            number = f"CHG{len(self.records) + 1:04d}"
            stage = itsm_change.STAGE_SCHEDULED if approved else itsm_change.STAGE_REJECTED
            self.records.append({**info, "number": number, "stage": stage, "risk": risk, "cab_reasons": problems})
            if approved:
                return f"{number} approved by the CAB (risk {risk}). `chg start {number}` when you are ready.", 0
            return "\n".join([f"{number} rejected:", *[f"- {p}" for p in problems]]), 1
        record = next((r for r in self.records if len(w) >= 2 and r["number"] == w[1]), None)
        if record and w[0] == "show":
            return json.dumps(record, indent=2), 0
        if record and w[0] == "start" and record["stage"] == itsm_change.STAGE_SCHEDULED:
            record["stage"] = itsm_change.STAGE_IMPLEMENT
            self._publish()
            return f"{record['number']} is in implementation.", 0
        if record and w[0] == "close" and record["stage"] == itsm_change.STAGE_IMPLEMENT and len(w) == 3 and len(w[2]) >= 15:
            record["stage"], record["review"] = itsm_change.STAGE_CLOSED, w[2]
            self._publish()
            return f"{record['number']} closed.", 0
        return ("usage: chg list|show N|raise actions=A,B justification='..' plan='..' backout='..' verify='..' impact='..'"
                "|start N|close N 'what you checked (15 characters or more)'"), 2


class ProjectVsphereConsole(_Shared, VsphereConsole):
    """`vc` with the actions a delivery needs; power-off, reset, snapshot revert and delete are change controlled."""

    engine_name = "vmware"
    _GATED = {("vm", "poweroff"): "poweroff", ("vm", "reset"): "reboot", ("vm", "revert"): "rollback",
              ("vm", "delete"): "delete"}

    def run(self, command):
        w = _words(command)[1:]
        word = self._GATED.get(tuple(w[:2]))
        if word and (refused := self.refusal(word)):
            return refused
        if w[:2] == ["vm", "add-disk"] and len(w) == 4 and w[3].isdigit():
            return _answer(self.act("add_disk", vm_name=w[2], size_gb=int(w[3])))
        if w[:2] in (["vm", "poweroff"], ["vm", "delete"]) and len(w) == 3:
            return _answer(self.act({"poweroff": "power_off", "delete": "delete_vm"}[w[1]], vm_name=w[2]))
        if w[:2] == ["vm", "reset"] and len(w) == 3:
            return _answer(self.act("reboot", vm_name=w[2]))
        if w[:2] == ["vm", "revert"] and len(w) == 4:
            snap = next((s for s in reversed(self.vm(w[2]).get("snapshots") or []) if s["name"] == w[3]), None)
            if snap is None:
                return f"vc: {w[2]} has no snapshot named {w[3]}", 1
            return _answer(self.act("revert_snapshot", vm_name=w[2], snapshot_id=snap["id"]))
        if w[:2] == ["datastore", "expand"] and len(w) == 4 and w[3].isdigit():
            return _answer(self.act("expand_datastore", name=w[2], datastore_name=w[2], size_gb=int(w[3]),
                                    add_gb=int(w[3])))
        if w[:2] == ["vm", "show"] and len(w) == 3:
            vm = self.vm(w[2])
            if not vm:
                return f"vc: no VM named {w[2]}", 1
            inventory = self.inventory()
            names = {x["id"]: x["name"] for x in inventory["datastores"] + inventory["hosts"]}
            keys = ("name", "power", "cpu", "memory_mb", "disk_gb", "ip", "guest_os", "snapshots")
            shown = {k: vm[k] for k in keys if k in vm}
            shown.update(host=names.get(vm.get("host_id")), datastore=names.get(vm.get("datastore_id")))
            return json.dumps(shown, indent=2, default=str), 0
        return super().run(command)


class ProjectCommvaultConsole(_Shared, CommvaultConsole):
    engine_name = "commvault"

    def run(self, command):
        w = _words(command)[1:]
        if w[:1] == ["add-vm"] and len(w) == 2:
            return _answer(self.act("vsa_add_vm", client=w[1]))
        return super().run(command)


class ProjectMonitoringConsole(_Shared, MonitoringConsole):
    engine_name = "monitoring"
    # Machines of the other technologies that already run node_exporter, so Prometheus can be pointed at them.
    EXPORTERS = {"api-prod-01": "10.20.30.42", "gpu-node-01": "10.90.0.31"}

    def open(self):
        super().open()
        self._follow()

    def _follow(self):
        """Put the exporters into the scrape world, unanswering while another console of this environment has their
        machine down."""
        entry = self.engine._load_session(self.sid)  # noqa: SLF001
        world = entry["state"]["mon"]["world"]
        for host, address in self.EXPORTERS.items():
            world["hosts"].setdefault(host, address)
            listener = world["listeners"].setdefault(f"{host}:9100",
                                                     json.loads(json.dumps(world["listeners"]["node-1:9100"])))
            # Longer than any scrape timeout: Prometheus reports "context deadline exceeded".
            listener["response_s"] = 3600.0 if company_env.outage(self.sid, host) else 0.05
        self.engine._save_session(self.sid, entry)  # noqa: SLF001

    def targets(self) -> dict:
        """{instance: health}, as the Targets page shows it now."""
        self._follow()
        body = self.act("prometheus_http", path="/api/v1/targets").get("body") or {}
        return {t["labels"].get("instance"): t["health"] for t in (body.get("data") or {}).get("activeTargets") or []}

    def run(self, command):
        self._follow()
        if _words(command)[1:] == ["targets"]:
            found = self.targets()
            return _rows([{"instance": k, "health": v} for k, v in found.items()], ("instance", "health")), 0
        return super().run(command)


class ProjectKubeConsole(_Shared, EngineConsole):
    """kubectl on the graded Kubernetes labs' cluster; changes to workloads are change controlled."""

    programs, module, login, engine_name = ("kubectl",), "k8s_engine", None, "kubernetes"
    _DEPLOY = ("set", "scale", "patch", "apply", "create", "delete", "edit")

    def run(self, command):
        w = _words(command)[1:]
        verb = "rollback" if w[:2] == ["rollout", "undo"] else "deploy" if w[:1] and w[0] in self._DEPLOY else ""
        if verb and (refused := self.refusal(verb)):
            return refused
        res = self.engine.run_command(self.sid, command, self.slug)
        return str(res.get("output") or "").rstrip("\n"), int(res.get("exit_code") or 0)

    def data(self) -> dict:
        return self.engine._load_session(self.sid)["state"]  # noqa: SLF001


class FloorConsole(_Shared, EngineConsole):
    """The data centre floor: `dc list`, and `dc fail|restore HOST` to pull and restore a server's power at its BMC."""

    programs, module, engine_name = ("dc",), "datacenter_engine", "datacenter"

    def servers(self) -> list:
        return self.engine._load(self.sid)["state"]["servers"]  # noqa: SLF001

    def run(self, command):
        w = _words(command)[1:]
        if w == ["list"]:
            return _rows(self.servers(), ("hostname", "power_state", "role")), 0
        if len(w) == 2 and w[0] in ("fail", "restore"):
            server = next((s for s in self.servers() if s.get("hostname") == w[1]), None)
            if server is None:
                return f"dc: no server named {w[1]}", 1
            return _answer(self.act("bmc_power", asset_id=server["id"], mode="off" if w[0] == "fail" else "on"))
        return "usage: dc list|fail HOST|restore HOST", 2


class ProjectAwsConsole(_Shared, AwsConsole):
    engine_name = "aws"

    def run(self, command):
        if "terminate-instances" in command and (refused := self.refusal("delete")):
            return refused
        return super().run(command)

    def data(self) -> dict:
        return self.engine._load(self.sid)["state"]  # noqa: SLF001


class ProjectTerraformConsole(_Shared, TerraformConsole):
    engine_name = "terraform"

    def run(self, command):
        word = "delete" if "destroy" in command else "deploy" if "apply" in command.split() else ""
        if word and (refused := self.refusal(word)):
            return refused
        return super().run(command)


CONSOLES: dict[str, type[Console]] = {
    "p-change": ChangeConsole, "p-vsphere": ProjectVsphereConsole, "p-commvault": ProjectCommvaultConsole,
    "p-monitoring": ProjectMonitoringConsole, "p-kube": ProjectKubeConsole, "p-floor": FloorConsole,
    "p-aws": ProjectAwsConsole, "p-terraform": ProjectTerraformConsole,
}
