"""Consoles added for the infra lessons (see lessons/rest_infra.py).

The engines are the ones behind the graded labs, but every world here starts healthy and is furnished for one lesson, so a
lesson never repeats a graded lab's fault.  A lesson names its world as `consoles=(("infra-windows", "key"),)`.
"""
from __future__ import annotations

from .lesson_consoles_more import OpenStackConsole, WindowsConsole, _answer, _pairs, _rows, _value, _words
from .lesson_consoles_tracks import VsphereConsole

# ═══════════════════════════════════════════════════════════════════ Windows
WINDOWS_WORLDS: dict = {}


def windows_world(key: str):
    def register(build):
        WINDOWS_WORLDS[key] = build
        return build
    return register


class InfraWindowsConsole(WindowsConsole):
    """PowerShell on a healthy Windows estate that the lesson furnished."""

    def open(self):
        from apps.vmware_sim import windows_engine as engine, windows_labs
        from apps.vmware_sim.windows_v2_facades import ensure_v2

        self.engine = engine
        world = engine._base_world()  # noqa: SLF001
        state = {"scenario_slug": "", "world": world, "goal": {}, "events": []}
        windows_labs.prep(state, "WIN-SRV-APP01", modules=("ActiveDirectory", "DnsServer", "GroupPolicy"))
        ensure_v2(world)
        state["graded"], state["lab_slug"] = True, ""
        WINDOWS_WORLDS[self.slug](world)
        engine._save_session(self.sid, {"session_id": self.sid, "scenario_slug": "", "state": state,  # noqa: SLF001
                                        "created_at": engine._now_iso()})  # noqa: SLF001

    def data(self) -> dict:
        return self.engine._load_session(self.sid)["state"]["world"]  # noqa: SLF001

    def tasks(self):
        return [] if self.engine._load_session(self.sid) else None  # noqa: SLF001


def _win_service(world, name, display, status, startup):
    world["services"].append({"name": name, "display": display, "status": status, "startup": startup, "depends_on": [],
                              "logon": "LocalSystem"})


@windows_world("services")
def _win_services(world):
    _win_service(world, "Fax", "Fax", "running", "automatic")
    _win_service(world, "FixitSync", "Fixit Inventory Sync", "stopped", "automatic")


@windows_world("new-starter")
def _win_new_starter(world):
    from apps.vmware_sim.windows_labs import add_user

    add_user(world, "rpatel", "Riya Patel", enabled=False)


@windows_world("share")
def _win_share(world):
    from apps.vmware_sim.windows_labs import add_dir

    win = world["win"]
    add_dir(win, "WIN-SRV-APP01", "D:\\Projects")
    win["shares"]["Projects"] = {"host": "WIN-SRV-APP01", "path": "D:\\Projects", "desc": "Engineering project files",
                                 "perms": [{"account": "Everyone", "type": "Allow", "right": "Full"},
                                           {"account": "BUILTIN\\Administrators", "type": "Allow", "right": "Full"}]}
    win["acl"]["D:\\Projects"] = {"aces": [{"principal": "Eng-Staff", "type": "Allow", "rights": "Modify"},
                                           {"principal": "BUILTIN\\Administrators", "type": "Allow", "rights": "FullControl"}]}


@windows_world("dns")
def _win_dns(world):
    world["win"]["dns"]["zones"]["apps.corp.fixitlab.local"] = {
        "type": "Primary", "ds": True, "dynamic": "Secure", "serial": 1,
        "aging": {"enabled": False, "refresh_h": 168, "norefresh_h": 168, "avail": 0}, "secure_secondaries": "NoTransfer",
        "secondary_servers": [], "notify": "NoNotify", "notify_servers": [],
        "records": [{"name": "web01", "type": "A", "data": "10.0.1.40", "ttl": 3600, "ts": 0}]}


@windows_world("scheduled")
def _win_scheduled(world):
    from apps.vmware_sim.windows_labs import add_dir, add_file

    win = world["win"]
    add_dir(win, "WIN-SRV-APP01", "C:\\Scripts")
    add_file(win, "WIN-SRV-APP01", "C:\\Scripts\\cleanup.ps1", 2048, 3)
    win["hosts"]["WIN-SRV-APP01"]["tasks"].append(
        {"name": "LegacyReport", "state": "Ready", "run_as": "SYSTEM", "author": "CORP\\administrator",
         "desc": "Old weekly report, replaced by the dashboard",
         "actions": [{"Execute": "cmd.exe", "Arguments": "/c C:\\Scripts\\report.cmd", "WorkingDirectory": ""}],
         "triggers": [{"Type": "Weekly", "At": "6am", "Enabled": True}]})


@windows_world("firewall")
def _win_firewall(world):
    world["win"]["firewall"]["rules"].append(
        {"name": "APP-LEGACY", "display": "Legacy app (any source)", "group": "", "enabled": True, "direction": "Inbound",
         "action": "Allow", "protocol": "TCP", "local_port": "8080", "remote": "Any",
         "profiles": ["Domain", "Private", "Public"]})


@windows_world("offboarding")
def _win_offboarding(world):
    from apps.vmware_sim import windows_model as m
    from apps.vmware_sim.windows_labs import add_user

    add_user(world, "dkim", "Daniel Kim", ["Domain Users", "Finance-RW", "Eng-Staff"])
    win = world["win"]
    win["computers"]["SALES-WS07"] = {"dn": f"CN=SALES-WS07,OU=Sales,OU=Workstations,{m.BASE_DN}", "groups": [],
                                      "applied": None, "applied_at": 0}
    win["ous"] = [f"OU=Workstations,{m.BASE_DN}", f"OU=Sales,OU=Workstations,{m.BASE_DN}", f"OU=Servers,{m.BASE_DN}",
                  f"CN=Computers,{m.BASE_DN}", f"OU=Retired,{m.BASE_DN}"]


@windows_world("password-policy")
def _win_password_policy(world):
    from apps.vmware_sim.windows_labs import add_user

    add_user(world, "svc-report", "Report Service", password_never_expires=True)


# ═══════════════════════════════════════════════════════════════════ VMware
class InfraVsphereConsole(VsphereConsole):
    """`vc` on the healthy default inventory, with the vSphere Client actions the deeper lessons use."""

    def tasks(self):
        return [] if self.engine._load_session(self.sid) else None  # noqa: SLF001

    def _named(self, name: str) -> dict:
        return next((v for v in self.data()["vms"] if v["name"] == name), {})

    def _snapshot_id(self, vm: str, name: str) -> str:
        return next((s["id"] for s in self._named(vm).get("snapshots") or [] if s["name"] == name), "")

    def run(self, command):
        w = _words(command)[1:]
        extra = {key: _value(value) for key, value in _pairs(w).items()}
        plain = [word for word in w if "=" not in word]
        if plain[:2] == ["vm", "clone"] and len(plain) == 4:
            return _answer(self.act("clone_vm", vm_name=plain[2], clone_name=plain[3]))
        if plain[:2] == ["vm", "deploy"] and len(plain) == 4:
            return _answer(self.act("deploy_from_template", template_name=plain[2], vm_name=plain[3]))
        if plain[:2] == ["vm", "convert-template"] and len(plain) == 4:
            return _answer(self.act("convert_to_template", vm_name=plain[2], template_name=plain[3]))
        if plain[:2] == ["vm", "set"] and len(plain) == 3 and extra:
            return _answer(self.act("edit_vm", vm_name=plain[2], **extra))
        if plain[:2] == ["vm", "disk-add"] and len(plain) == 3 and extra:
            return _answer(self.act("add_disk", vm_name=plain[2], **extra))
        if plain[:2] in (["vm", "revert"], ["vm", "snapshot-remove"]) and len(plain) == 4:
            action = "revert_snapshot" if plain[1] == "revert" else "delete_snapshot"
            return _answer(self.act(action, vm_name=plain[2], snapshot_id=self._snapshot_id(plain[2], plain[3])))
        if plain[:2] == ["vm", "info"] and len(plain) == 3:
            vm = self._named(plain[2])
            if not vm:
                return f"vc: no VM named {plain[2]}", 1
            disks = ", ".join(f"{d.get('capacity_gb')} GB" for d in vm.get("disks") or [])
            snapshots = ", ".join(s["name"] for s in vm.get("snapshots") or []) or "none"
            return (f"name: {vm['name']}\npower: {vm['power']}\ncpu: {vm['cpu']}\nmemory_mb: {vm['memory_mb']}\n"
                    f"disks: {disks}\nsnapshots: {snapshots}\nannotation: {vm.get('annotation', '')}"), 0
        if plain == ["template", "list"]:
            return _rows(self.data()["templates"], ("name", "cpu", "memory_mb", "disk_gb")), 0
        if plain[:2] == ["datastore", "expand"] and len(plain) == 3 and extra:
            return _answer(self.act("expand_datastore", datastore=plain[2], **extra))
        if plain == ["role", "list"]:
            return "\n".join(self.data()["roles_catalog"]), 0
        if plain[:2] == ["role", "create"] and len(plain) == 3:
            return _answer(self.act("create_role", name=plain[2]))
        if plain == ["user", "list"]:
            return _rows(self.data()["vcenter_users"], ("username", "role", "enabled")), 0
        if plain[:2] == ["user", "create"] and len(plain) == 3:
            return _answer(self.act("create_vcenter_user", username=plain[2], **{k: str(v) for k, v in extra.items()}))
        if plain[:2] == ["user", "set-role"] and len(plain) == 4:
            return _answer(self.act("assign_user_role", username=plain[2], role=plain[3]))
        if plain == ["alarm", "list"]:
            return _rows(self.data()["alarm_definitions"], ("name", "entity_type", "metric", "threshold", "severity")), 0
        if plain[:2] == ["alarm", "create"] and len(plain) == 3:
            return _answer(self.act("create_alarm_definition", name=plain[2], **extra))
        return super().run(command)


# ═══════════════════════════════════════════════════════════════════ OpenStack
OPENSTACK_WORLDS: dict = {}


def openstack_world_for(key: str):
    def register(builder):
        OPENSTACK_WORLDS[key] = builder
        return builder
    return register


class InfraOpenStackConsole(OpenStackConsole):
    """The `openstack` client on a healthy cloud with the full operator rules, furnished for the lesson."""

    programs = ("openstack", "ssh", "ping", "curl")

    def open(self):
        from apps.vmware_sim import openstack_engine as engine, openstack_world

        self.engine = engine
        state = engine._base_state()  # noqa: SLF001
        openstack_world.base_world(state)
        state["session"] = {"logged_in": True, "user": "admin"}
        state["graded"], state["lab_slug"] = True, ""
        OPENSTACK_WORLDS[self.slug](state)
        openstack_world.refresh(state)
        engine._save(self.sid, {"scenario_slug": "", "state": state})  # noqa: SLF001

    def data(self) -> dict:
        from apps.vmware_sim import openstack_world

        entry = self.engine._load(self.sid)  # noqa: SLF001
        if openstack_world.settle(entry["state"]):  # run() has already made pending transitions due
            self.engine._save(self.sid, entry)  # noqa: SLF001
        return entry["state"]

    def tasks(self):
        return [] if self.engine._load(self.sid) else None  # noqa: SLF001


@openstack_world_for("healthy")
def _os_healthy(state):
    pass


def _os_server(state, name: str, volume: str, size: int, groups: list, host: str) -> dict:
    from apps.vmware_sim import openstack_world

    project = state["project"]["name"]
    inst = openstack_world.add_instance(state, name, "m1.small", "ubuntu-22.04", "private", project=project,
                                        host=host, sgs=groups)
    openstack_world.add_volume(state, volume, size, project=project, attach=inst["id"])
    return inst


@openstack_world_for("replace")
def _os_replace(state):
    from apps.vmware_sim import openstack_world

    inst = _os_server(state, "shop-01", "shop-data", 40, ["web"], "compute-02")
    state["floating_ips"].append({"id": openstack_world.uuid(), "address": "172.24.4.100", "pool": "public",
                                  "status": "ACTIVE", "instance": inst["id"], "project": state["project"]["name"]})


@openstack_world_for("backup")
def _os_backup(state):
    _os_server(state, "db-01", "db-data", 30, ["default"], "compute-03")


CONSOLES: dict = {"infra-windows": InfraWindowsConsole, "infra-vsphere": InfraVsphereConsole,
                  "infra-openstack": InfraOpenStackConsole}
