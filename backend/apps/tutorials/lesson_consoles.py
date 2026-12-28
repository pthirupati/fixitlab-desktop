"""Technology consoles a lesson can open beside its Linux machine.

A lesson that names a console gets a private copy of the same engine the graded labs use: the commands of that
technology typed in the lesson terminal change the engine's state, and the lesson's tasks are the engine lab's own
state checks.  Nothing is scripted per command.  The engine session is new for every machine, so replaying the stored
commands rebuilds it exactly like the rest of the machine.
"""
from __future__ import annotations

import uuid

ONTAP_PROGRAMS = ("volume", "vserver", "aggr", "storage", "lun", "snapmirror", "snapshot", "qos", "cifs", "mount-test")
_TF_DIR = "/root/infra"
_TF_SUFFIXES = (".tf", ".tfvars", ".hcl")


class Console:
    programs: tuple | None = ()     # None: the console answers every command

    def __init__(self, env, slug: str):
        self.env, self.slug, self.sid = env, slug, str(uuid.uuid4())
        self.open()

    def owns(self, words: list[str]) -> bool:
        return self.programs is None or words[0] in self.programs

    def open(self) -> None:
        raise NotImplementedError

    def run(self, command: str) -> tuple[str, int]:
        raise NotImplementedError

    def tasks(self) -> list[dict] | None:
        raise NotImplementedError

    def alive(self) -> bool:
        return self.tasks() is not None

    def before_shell(self) -> None:
        pass

    def after_shell(self) -> None:
        pass

    def done(self, task_id: str) -> tuple[bool, str]:
        task = next((t for t in self.tasks() or [] if t["id"] == task_id), None)
        if task is None:
            return False, "This machine has expired. Use Reset lesson to start a fresh one."
        return bool(task["done"]), task.get("detail") or task.get("text", "Not done yet.")


def _shellish(res: dict) -> tuple[str, int]:
    """Output and exit status of an engine's CLI answer."""
    ok = bool(res.get("ok"))
    text = res.get("stdout") or res.get("output") or ""
    if not text:
        text = (res.get("stderr") or res.get("message") or "") if ok else (res.get("stderr") or res.get("error") or "command failed")
    elif res.get("stderr"):
        text = f"{text}\n{res['stderr']}"
    return str(text).rstrip("\n"), int(res.get("rc", 0 if ok else 1) or 0)


class NetAppConsole(Console):
    programs = ONTAP_PROGRAMS

    def open(self):
        from apps.vmware_sim import netapp_engine as engine
        self.engine = engine
        engine.get_state(self.sid, self.slug)
        engine.apply_action(self.sid, "login", {})

    def run(self, command):
        return _shellish(self.engine.run_command(self.sid, command))

    def tasks(self):
        return self.engine.lab_task_results(self.sid, self.slug)


class _CloudConsole(Console):
    module = ""

    def open(self):
        from importlib import import_module
        self.engine = import_module(f"apps.vmware_sim.{self.module}")
        self.engine.get_state(self.sid, self.slug)
        self.engine.apply_action(self.sid, "login", {})

    def run(self, command):
        return _shellish(self.engine.run_command(self.sid, command))

    def tasks(self):
        return self.engine.lab_task_results(self.sid, self.slug)


class GcpConsole(_CloudConsole):
    programs, module = ("gcloud", "gsutil"), "gcp_engine"


class AzureConsole(_CloudConsole):
    programs, module = ("az",), "azure_engine"


class AwsConsole(Console):
    programs = ("aws",)

    def open(self):
        from apps.vmware_sim import aws_engine as engine
        self.engine = engine
        engine.get_state(self.sid, self.slug)

    def run(self, command):
        import shlex

        from apps.labs.provisioner.simulation import aws_cli

        try:
            words = shlex.split(command)
        except ValueError as exc:
            return f"bash: {exc}", 2
        # the CLI reads the session from the shell; files named with file:// come from this machine
        state = self.env.state
        saved = (getattr(state, "session_id", ""), getattr(state, "scenario_slug", ""))
        state.session_id, state.scenario_slug = self.sid, self.slug
        try:
            out = aws_cli.run(self.env.shell, words)
        finally:
            state.session_id, state.scenario_slug = saved
        return str(out), out.code

    def tasks(self):
        return self.engine.lab_task_results(self.sid, self.slug)


class TerraformConsole(Console):
    """The lab's Terraform files are mirrored into /root/infra, so they are read and edited with the normal tools."""

    programs = ("terraform",)

    def open(self):
        from apps.vmware_sim import terraform_engine as engine
        self.engine = engine
        engine.get_state(self.sid, self.slug)
        self.before_shell()

    def _files(self) -> dict:
        entry = self.engine._load(self.sid)  # noqa: SLF001
        return dict((entry or {}).get("state", {}).get("files") or {})

    def run(self, command):
        res = self.engine.apply_action(self.sid, "terraform_cli", {"command": command})
        self.before_shell()
        return _shellish(res)

    def before_shell(self):
        from apps.labs.provisioner.simulation.linux_labs import mkdir, mkfile
        from apps.labs.provisioner.simulation.lw_fs import remove_node

        state = self.env.state
        files = self._files()
        mkdir(state, _TF_DIR)
        for name, content in files.items():
            path = f"{_TF_DIR}/{name}"
            mkdir(state, path.rsplit("/", 1)[0])
            mkfile(state, path, content)
        for path in [p for p in state.vfs if p.startswith(f"{_TF_DIR}/") and p.endswith(_TF_SUFFIXES)]:
            if path[len(_TF_DIR) + 1:] not in files:
                remove_node(state, path)

    def after_shell(self):
        state = self.env.state
        before = self._files()
        now = {p[len(_TF_DIR) + 1:]: n.get("content") or "" for p, n in state.vfs.items()
               if p.startswith(f"{_TF_DIR}/") and p.endswith(_TF_SUFFIXES) and n.get("type") == "file"}
        changed = {name: text for name, text in now.items() if before.get(name) != text}
        if changed:
            self.engine.apply_action(self.sid, "save_files", {"files": changed})
        for name in before:
            if name.endswith(_TF_SUFFIXES) and name not in now:
                self.engine.apply_action(self.sid, "delete_file", {"path": name})

    def tasks(self):
        return self.engine.lab_task_results(self.sid, self.slug)


class AnsibleConsole(Console):
    """An Ansible control node: playbooks run for real against the modelled managed hosts."""

    programs = ("ansible", "ansible-playbook", "ansible-inventory", "ansible-vault", "ansible-galaxy", "ansible-doc")

    def open(self):
        from apps.vmware_sim import awx_engine as engine
        self.engine = engine
        engine.get_state(self.sid, self.slug)
        engine.apply_action(self.sid, "login", {})

    def run(self, command):
        res = self.engine.apply_action(self.sid, "cli", {"command": command})
        if not res.get("ok"):
            return str(res.get("error") or "command failed"), 1
        return "\n".join(res.get("lines") or []), int(res.get("rc") or 0)

    def tasks(self):
        return self.engine.lab_task_results(self.sid, self.slug)

    def state(self) -> dict:
        return self.engine._load(self.sid)["state"]  # noqa: SLF001


class ControlNodeConsole(AnsibleConsole):
    """A lesson that lives entirely on the control node: its own ls, cat and echo see the playbooks."""

    programs = None


class NetlabConsole(Console):
    """A small network of routers, switches and hosts; `on DEVICE COMMAND` types one line on that device's console."""

    programs = ("on",)

    def open(self):
        from apps.vmware_sim import netlab_engine as engine
        self.engine = engine
        engine.get_state(self.sid, self.slug)

    def run(self, command):
        parts = command.split(None, 2)
        if len(parts) < 3:
            return "usage: on DEVICE COMMAND  (for example: on PC-A ip route)", 2
        res = self.engine.apply_action(self.sid, "cli", {"device": parts[1], "line": parts[2]})
        if not res.get("ok"):
            return str(res.get("error") or "command failed"), 1
        return str(res.get("output") or "").rstrip("\n"), 0 if res.get("accepted") else 1

    def tasks(self):
        return self.engine.lab_task_results(self.sid, self.slug)


CONSOLES: dict[str, type[Console]] = {
    "netapp": NetAppConsole, "gcp": GcpConsole, "azure": AzureConsole, "aws": AwsConsole,
    "terraform": TerraformConsole, "ansible": AnsibleConsole, "control-node": ControlNodeConsole, "netlab": NetlabConsole,
}
