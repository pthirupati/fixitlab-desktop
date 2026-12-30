"""Consoles for the storage-group lessons, each on a small world written by the lesson itself (see rest_storage.py).

A lesson registers its world with `lesson_consoles_depth.world("storage-...")` and names one of these consoles, so
nothing here repeats the network, array or account of a graded lab.
"""
from __future__ import annotations

from .lesson_consoles import ONTAP_PROGRAMS, AzureConsole, GcpConsole, NetAppConsole
from .lesson_consoles_depth import WORLDS, _World, _build
from .lesson_consoles_more import NmapConsole, WiresharkConsole, _answer, _rows, _words
from .lesson_consoles_tracks import CommvaultAdminConsole, PowerMaxAdminConsole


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


class WiresharkWorld(WiresharkConsole):
    """`ws` on a capture written by the lesson: the packet list, display filters, details, conversations, Follow Stream."""

    def open(self):
        from apps.vmware_sim import wireshark_engine

        self.engine = wireshark_engine
        entry = wireshark_engine._ensure_session(self.sid, "")  # noqa: SLF001
        state = entry["state"]
        state.update(display_filter="", capture_filter="", hosts={}, task="", views=[], follows=[], findings={})
        WORLDS[self.slug](state)
        wireshark_engine._save_session(self.sid, entry)  # noqa: SLF001

    def data(self) -> dict:
        return self.engine._load_session(self.sid)["state"]  # noqa: SLF001

    def alive(self):
        return self.engine._load_session(self.sid) is not None  # noqa: SLF001

    def tasks(self):
        return []

    def _record(self, key: str, item=None, finding=None):
        entry = self.engine._load_session(self.sid)  # noqa: SLF001
        if finding is None:
            entry["state"].setdefault(key, []).append(item)
            del entry["state"][key][:-60]
        else:
            entry["state"].setdefault("findings", {})[key] = finding
        self.engine._save_session(self.sid, entry)  # noqa: SLF001

    def _view(self) -> list:
        state = self.data()
        return [p for p in state["all_packets"] if self.engine.matches_display_filter(p, state.get("display_filter", ""))]

    def _table(self, packets: list) -> str:
        columns = ("no", "time", "src", "dst", "protocol", "length", "info")
        rows = [{**{k: p.get(k) for k in columns}, "time": f"{p['time']:.6f}"} for p in packets[:80]]
        return f"{_rows(rows, columns)}\n{len(packets)} packets displayed"

    def run(self, command):
        w = _words(command)[1:]
        if w == ["show"]:
            return self._table(self._view()), 0
        if w[:1] == ["filter"]:
            res = self.act("set_display_filter", filter=" ".join(w[1:]))
            if not res.get("ok"):
                return _answer(res)
            view = self._view()
            self._record("views", {"filter": " ".join(w[1:]), "frames": [p["no"] for p in view]})
            return self._table(view), 0
        if len(w) == 2 and w[0] == "select" and w[1].isdigit():
            res = self.act("select_packet", packet_no=int(w[1]))
            if not res.get("ok"):
                return _answer(res)
            packet = next(p for p in self.data()["all_packets"] if p["no"] == int(w[1]))
            tree = self.engine._dissect(packet)  # noqa: SLF001
            return "\n".join("  " * row["depth"] + row["label"] for row in tree), 0
        if w[:1] == ["conversations"] and len(w) <= 2:
            res = self.act("stats_conversations", type=(w[1] if len(w) == 2 else "tcp"))
            columns = ("stream", "a", "a_port", "b", "b_port", "packets", "bytes", "duration")
            return _answer(res, _rows(res.get("rows") or [], columns))
        if len(w) == 2 and w[0] == "follow" and w[1].isdigit():
            turns = self.data().get("payloads", {}).get(w[1])
            if not turns:
                return f"ws: TCP stream {w[1]} has no application data to follow", 1
            self._record("follows", int(w[1]))
            return "\n".join(f"--- {'client' if t['direction'] == 'c2s' else 'server'} ---\n{t['data']}" for t in turns), 0
        if len(w) >= 2 and w[0] == "finding" and all("=" in item for item in w[1:]):
            for item in w[1:]:
                key, value = item.split("=", 1)
                self._record(key, finding=value)
            return "recorded", 0
        return "usage: ws show|filter EXPRESSION|select FRAME|conversations [tcp|udp|ipv4]|follow STREAM|finding name=value ...", 2


class NetAppWorld(_World, NetAppConsole):
    """The ONTAP clustershell on a cluster whose volumes and faults the lesson wrote."""

    programs = (*ONTAP_PROGRAMS, "cluster", "system", "network", "security", "event", "write-test", "advance-time")

    def open(self):
        _build(self, "netapp_engine")
        self.engine.apply_action(self.sid, "login", {})

    def tasks(self):
        return []


class PowerMaxWorld(_World, PowerMaxAdminConsole):
    """`pmax` on an array the lesson wrote: every Unisphere action the lessons use, plus the derived views."""

    ACTIONS = (*PowerMaxAdminConsole.ACTIONS, "create_host", "create_zone", "create_port_group", "expand_volume", "rescan_host",
               "set_host_io_limit", "create_user", "modify_user", "lock_user", "switch_user", "terminate_snapshot", "advance_time",
               "srdf_split", "srdf_establish", "srdf_failover", "srdf_failback", "simulate_write", "delete_masking_view",
               "remove_volumes_from_sg", "delete_storage_group", "delete_volume", "delete_host", "delete_zone")

    def open(self):
        _build(self, "dellemc_engine")
        self.act("login")

    def run(self, command):
        import json

        from apps.vmware_sim import dellemc_model as model

        w = _words(command)[1:]
        if w == ["show", "srp"]:
            return json.dumps(model.srp_stats(self.data()), indent=2), 0
        if w == ["show", "performance"]:
            return json.dumps(model.performance(self.data()), indent=2), 0
        if w[:2] == ["show", "host"] and len(w) == 3:
            state = self.data()
            logins = {i: model.initiator_logins(state, i) for h in state["hosts"] if h["name"] == w[2] for i in h["initiators"]}
            return json.dumps({**model.host_view(state, w[2]), "logins": logins}, indent=2), 0
        return super().run(command)

    def tasks(self):
        return []


class CommvaultWorld(_World, CommvaultAdminConsole):
    """`cv` on a CommCell the lesson wrote."""

    ACTIONS = (*CommvaultAdminConsole.ACTIONS, "expand_library", "run_restore", "ma_services", "library_failover")

    def open(self):
        _build(self, "commvault_engine")
        self.act("login")

    def run(self, command):
        out = super().run(command)
        if _words(command)[1:2] in (["run_restore"], ["run_aux_copy"]):
            self._wait()
        return out

    def tasks(self):
        return []


class AzureWorld(_World, AzureConsole):
    """`az` on a subscription whose resources the lesson wrote."""

    def open(self):
        _build(self, "azure_engine")
        self.engine.apply_action(self.sid, "login", {})

    def tasks(self):
        return []


class GcpWorld(_World, GcpConsole):
    """`gcloud` and `gsutil` on a project whose resources the lesson wrote."""

    def open(self):
        _build(self, "gcp_engine")
        self.engine.apply_action(self.sid, "login", {})

    def tasks(self):
        return []


CONSOLES: dict = {"storage-gcp": GcpWorld, "storage-azure": AzureWorld, "storage-commvault": CommvaultWorld, "storage-powermax": PowerMaxWorld, "storage-netapp": NetAppWorld, "storage-nmap": NmapWorld, "storage-wireshark": WiresharkWorld}
