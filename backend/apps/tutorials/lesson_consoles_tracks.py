"""Consoles used by the learning-track lessons, on the same engines as the graded labs.

Same rule as lesson_consoles.py: what is typed changes a private engine session and the lesson's checks read that state.
Where a product is normally driven from a web console, the terminal command here stands in for the button of the same
name and calls the same engine action.
"""
from __future__ import annotations

import json

from .lesson_consoles import _shellish
from .lesson_consoles_more import (CommvaultConsole, EngineConsole, PowerMaxConsole, VMwareConsole, WiresharkConsole, _answer,
                                   _pairs, _rows, _value, _words)


def _payload(words: list[str]) -> dict:
    return {key: _value(value) for key, value in _pairs(words).items()}


class KubeConsole(EngineConsole):
    """The graded Kubernetes labs' cluster: its own shell, so kubectl, manifests and pipes behave as in the labs."""

    programs, module, login = None, "k8s_engine", None

    def run(self, command):
        res = self.engine.run_command(self.sid, command, self.slug)
        return str(res.get("output") or "").rstrip("\n"), int(res.get("exit_code") or 0)

    def data(self) -> dict:
        return self.engine._load_session(self.sid)["state"]  # noqa: SLF001


class DockerHostConsole(EngineConsole):
    """The graded Docker labs' host: its own shell, daemon and files."""

    programs, module, login = None, "docker_engine", None
    keeps_sudo = True  # the engine refuses service control without sudo, as a real host does

    def run(self, command):
        res = self.act("cli", line=command)
        return str(res.get("output") or "").rstrip("\n"), int(res.get("exit") or 0)

    def data(self) -> dict:
        return self.engine._load_session(self.sid)["state"]  # noqa: SLF001


class VsphereConsole(VMwareConsole):
    """`vc` with the rest of the vSphere Client actions the track lessons use."""

    def data(self) -> dict:
        return self.engine._load_session(self.sid)["state"]  # noqa: SLF001

    def run(self, command):
        w = _words(command)[1:]
        if w[:2] == ["vm", "snapshot"] and len(w) == 4:
            return _answer(self.act("take_snapshot", vm_name=w[2], snapshot_name=w[3]))
        if w[:2] == ["vm", "migrate"] and len(w) == 4:
            return _answer(self.act("migrate_vm", vm_name=w[2], target_host=w[3]))
        if w[:2] == ["vm", "create"] and len(w) >= 3:
            return _answer(self.act("create_vm", name=w[2], **_payload(w[3:])))
        if w[:2] == ["vm", "poweroff"] and len(w) == 3:
            return _answer(self.act("power_off_guest", vm_name=w[2]))
        if w[:2] == ["host", "enter-maintenance"] and len(w) == 3:
            return _answer(self.act("enter_maintenance", host_name=w[2]))
        if w in (["ha", "enable"], ["drs", "enable"]):
            return _answer(self.act(f"enable_{w[0]}"))
        if w == ["vm", "placement"]:
            names = {h["id"]: h["name"] for h in self.data()["hosts"]}
            rows = [{"name": v["name"], "host": names.get(v.get("host_id"), "")} for v in self.data()["vms"]]
            return _rows(rows, ("name", "host")), 0
        return super().run(command)


class CommvaultAdminConsole(CommvaultConsole):
    """`cv ACTION name=value` for the Command Center actions beyond the basic `cv` verbs, and `cv show TABLE`."""

    ACTIONS = ("add_client", "create_subclient", "enable_policy", "set_retention", "create_schedule", "enable_schedule",
               "run_aux_copy")

    def run(self, command):
        w = _words(command)[1:]
        if w[:1] == ["show"] and len(w) == 2:
            table = self.data().get(w[1])
            if not isinstance(table, list):
                return "cv: show clients|subclients|storage_policies|schedules|libraries|media_agents", 1
            return "\n".join(json.dumps(row, default=str)[:400] for row in table[:20]), 0
        if w and w[0].replace("-", "_") in self.ACTIONS:
            return _answer(self.act(w[0].replace("-", "_"), **_payload(w[1:])))
        return super().run(command)


class PowerMaxAdminConsole(PowerMaxConsole):
    """`pmax ACTION name=value` for the Unisphere actions beyond the basic `pmax` verbs."""

    ACTIONS = ("create_storage_group", "create_volume", "create_snapshot", "link_snapshot", "unlink_snapshot")

    def run(self, command):
        w = _words(command)[1:]
        if w and w[0].replace("-", "_") in self.ACTIONS:
            return _answer(self.act(w[0].replace("-", "_"), **_payload(w[1:])))
        return super().run(command)


class CaptureStatsConsole(WiresharkConsole):
    """`ws` with the Statistics menu: conversations and Follow TCP Stream."""

    def data(self) -> dict:
        return self.engine._load_session(self.sid)["state"]  # noqa: SLF001

    def run(self, command):
        w = _words(command)[1:]
        if w[:1] == ["conversations"] and len(w) <= 2:
            res = self.act("stats_conversations", type=(w[1] if len(w) == 2 else "tcp"))
            rows = res.get("rows") or []
            return _answer(res, _rows(rows[:20], tuple(rows[0])) if rows else "no conversations")
        if w[:1] == ["follow"] and len(w) == 2 and w[1].isdigit():
            res = self.act("follow_tcp_stream", index=int(w[1]))
            return _shellish({**res, "output": json.dumps({k: v for k, v in res.items() if k not in ("ok", "message")},
                                                          default=str)[:2000]}) if res.get("ok") else _answer(res)
        return super().run(command)


CONSOLES = {
    "kube": KubeConsole, "dockerhost": DockerHostConsole, "vsphere": VsphereConsole, "commvault-admin": CommvaultAdminConsole,
    "powermax-admin": PowerMaxAdminConsole, "capture-stats": CaptureStatsConsole,
}
