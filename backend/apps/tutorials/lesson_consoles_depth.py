"""Consoles whose world is written for one lesson.

The same engines as the graded labs, but the network, workspace, fleet or account is built by the lesson itself, so a
lesson can teach a problem without repeating (or giving away) a graded lab.  A lesson names its world as
`consoles=(("netlab-world", "key"),)`; the lesson module registers the key with `@world("key")`.
"""
from __future__ import annotations

from importlib import import_module

from .lesson_consoles import AnsibleConsole, AwsConsole, NetlabConsole, TerraformConsole, _shellish
from .lesson_consoles_tracks import DockerHostConsole, KubeConsole

WORLDS: dict = {}


def world(key: str):
    def register(build):
        if key in WORLDS:
            raise ValueError(f"duplicate lesson world {key}")
        WORLDS[key] = build
        return build
    return register


def _build(console, module: str, *prepare: str) -> None:
    """Start an engine session and replace its world with the lesson's."""
    engine = import_module(f"apps.vmware_sim.{module}")
    console.engine = engine
    engine.get_state(console.sid, "")
    entry = engine._load(console.sid)  # noqa: SLF001
    for name in prepare:
        getattr(engine, name)(entry["state"])
    WORLDS[console.slug](entry["state"])
    engine._save(console.sid, entry)  # noqa: SLF001


class _World:
    def data(self) -> dict:
        return self.engine._load(self.sid)["state"]  # noqa: SLF001


class NetlabWorld(_World, NetlabConsole):
    def open(self):
        _build(self, "netlab_engine")

    def tasks(self):
        return []


class TerraformWorld(_World, TerraformConsole):
    """A Terraform workspace with its state and account; `aws` reads that account."""

    programs = ("terraform", "aws")

    def open(self):
        _build(self, "terraform_engine")
        self.before_shell()

    def run(self, command):
        action = "aws_cli" if command.startswith("aws ") else "terraform_cli"
        res = self.engine.apply_action(self.sid, action, {"command": command})
        self.before_shell()
        return str(res.get("output") or res.get("error") or "").rstrip("\n"), int(res.get("rc", 0 if res.get("ok") else 1))

    def tasks(self):
        return []


class AnsibleWorld(_World, AnsibleConsole):
    """A control node whose project, inventory and managed hosts the lesson wrote."""

    programs = None

    def open(self):
        _build(self, "awx_engine")
        self.engine.apply_action(self.sid, "login", {})

    def tasks(self):
        return []


class AwsWorld(_World, AwsConsole):
    def open(self):
        _build(self, "aws_engine", "ensure_v2")

    def run(self, command):
        """Run through the machine's shell, so `$(aws ... --query ...)` can pass one answer to the next command."""
        state = self.env.state
        saved = (getattr(state, "session_id", ""), getattr(state, "scenario_slug", ""))
        state.session_id, state.scenario_slug = self.sid, self.slug
        try:
            output = str(self.env.shell.run(command))
            return output, state.last_exit_code or 0
        finally:
            state.session_id, state.scenario_slug = saved

    def tasks(self):
        return []


class _HostWorld(_World):
    """A Docker host or cluster built by the lesson, on the same "graded" runtime model the labs use."""

    def open(self):
        self.engine = import_module(f"apps.vmware_sim.{self.module}")
        state = self.build()
        state["graded"], state["lab_slug"] = True, self.slug
        state["goal"] = {"title": self.slug, "objective": ""}
        self.finish(state)
        self.engine._save_session(self.sid, {"session_id": self.sid, "scenario_slug": self.slug, "state": state,  # noqa: SLF001
                                             "created_at": self.engine._now_iso()})  # noqa: SLF001

    def data(self) -> dict:
        return self.engine._load_session(self.sid)["state"]  # noqa: SLF001

    def tasks(self):
        return [] if self.engine._load_session(self.sid) else None  # noqa: SLF001


class DockerWorld(_HostWorld, DockerHostConsole):
    def build(self) -> dict:
        state = import_module("apps.vmware_sim.docker_labs").base_world(self.slug)
        WORLDS[self.slug](state)
        return state

    def finish(self, state: dict) -> None:
        """A Docker world calls finish_setup itself, before it plants faults that must survive it."""


class KubeWorld(_HostWorld, KubeConsole):
    def build(self) -> dict:
        state = import_module("apps.vmware_sim.k8s_world").new_world(seed=self.slug)
        WORLDS[self.slug](state)
        return state

    def finish(self, state: dict) -> None:
        import_module("apps.vmware_sim.k8s_world").finish_setup(state)


CONSOLES = {"netlab-world": NetlabWorld, "terraform-world": TerraformWorld, "control-node-world": AnsibleWorld,
            "aws-world": AwsWorld, "dockerhost-world": DockerWorld, "kube-world": KubeWorld}

__all__ = ["CONSOLES", "WORLDS", "world", "_shellish"]
