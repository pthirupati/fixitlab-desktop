"""Consoles for the storage-group lessons, each on a small world written by the lesson itself (see rest_storage.py).

A lesson registers its world with `lesson_consoles_depth.world("storage-...")` and names one of these consoles, so
nothing here repeats the network, array or account of a graded lab.
"""
from __future__ import annotations

from .lesson_consoles_depth import WORLDS
from .lesson_consoles_more import NmapConsole


class NmapWorld(NmapConsole):
    """nmap and the report form on the lesson's own network; files nmap writes appear in /root."""

    programs = ("nmap", "finding", "ndiff")

    def open(self):
        from apps.vmware_sim import nmap_engine

        self.engine = nmap_engine
        nmap_engine.get_state(self.sid, "")
        entry = nmap_engine._load_session(self.sid)  # noqa: SLF001
        WORLDS[self.slug](entry["state"])
        nmap_engine._save_session(self.sid, entry)  # noqa: SLF001
        self._mirror()

    def data(self) -> dict:
        return self.engine._load_session(self.sid)["state"]  # noqa: SLF001

    def alive(self):
        return self.engine._load_session(self.sid) is not None  # noqa: SLF001

    def tasks(self):
        return []

    def _mirror(self):
        from apps.labs.provisioner.simulation.linux_labs import mkfile

        for name, text in (self.data().get("files") or {}).items():
            mkfile(self.env.state, f"/root/{name}", text)

    def run(self, command):
        words = command.split()
        if words[:1] == ["finding"] or words[:2] == ["sudo", "finding"]:
            return super().run(command)
        res = self.act("scan", command=command)
        self._mirror()
        if not res.get("ok"):
            return str(res.get("error") or "command failed"), 1
        return str((res.get("scan") or {}).get("output") or res.get("shell_output") or ""), 0


CONSOLES: dict = {"storage-nmap": NmapWorld}
