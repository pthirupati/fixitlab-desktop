"""Graded Windows Server labs: registry + shared helpers.

Each lab is a planted fault in the graded Windows model (`windows_model`) plus a checklist of predicates over that model
(never a marker flag). A lab passes only when every task holds and every constraint (no collateral damage) holds.
Family modules register their labs at import time:

    from .windows_labs import register, prep, ...
"""

from __future__ import annotations

from . import graded_labs
from . import windows_model as m

LABS = graded_labs.LabSet("windows", families=("windows_labs_ad", "windows_labs_net", "windows_labs_sys", "windows_labs_boot", "windows_labs_host", "windows_labs_sec", "windows_labs_dir", "windows_labs_practice", "windows_product"))
register = LABS.register

ENVIRONMENT = ("FixitLab's Windows Server estate for corp.fixitlab.local: DC01 (PDC emulator, DNS) and DC02, the file server FS01, the application "
               "server WIN-SRV-APP01, DHCP01, the engineering workstation WS-ENG-04 and the admin workstation ADMIN-WS01.")
LIMITS = ["A training model of a Windows Server estate, not a real one: the PowerShell console supports a documented subset of cmdlets and tells you plainly "
          "when a command or parameter is not available; output layouts are simplified; time moves a little with each command; nothing was measured on real hardware."]


def yes(cond: bool, why: str) -> tuple[bool, str]:
    return (True, "") if cond else (False, why)


def W(state: dict) -> dict:
    return state["world"]["win"]


def WORLD(state: dict) -> dict:
    return state["world"]


def seen(state: dict, kind: str, **kw) -> bool:
    return m.saw(W(state), kind, **kw)


def seen_event(state: dict, host: str, event_id: int, log: str = "") -> bool:
    for e in W(state).get("evidence", []):
        if e["kind"] == "event" and str(e.get("host", "")).lower() == host.lower() and str(event_id) in str(e.get("ids", "")).split(","):
            if not log or log.lower() in str(e.get("log", "")).lower():
                return True
    return False


def add_host(win: dict, name: str, ip: str, kind: str = "member", services: list | None = None, modules: list | None = None, **extra) -> dict:
    h = m._host(ip, kind, services or [], modules=list(modules or []), **extra)
    win["hosts"][name] = h
    return h


def give_modules(win: dict, host: str, *mods: str) -> None:
    h = win["hosts"][host]
    h["modules"] = sorted(set(h.get("modules", [])) | set(mods))


def prep(state: dict, console: str, *, modules: tuple = (), roles: tuple = (), cwd: str = "C:\\Users\\Administrator", ip: str | None = None) -> tuple[dict, dict]:
    """Point the session at `console`, build the graded model and return (world, win)."""
    world = state["world"]
    win = m.ensure_win(world, console)
    win["console"] = console
    win["cwd"] = cwd
    world["computer_name"] = console
    world["network"]["hostname"] = console
    if console not in win["hosts"]:
        add_host(win, console, ip or "10.0.1.99", "member")
    h = win["hosts"][console]
    if ip:
        h["ip"] = ip
    world["network"]["adapters"][0]["ipv4"] = h["ip"]
    give_modules(win, console, *modules)
    if roles:
        h["roles"] = sorted(set(h.get("roles", [])) | set(roles))
    for s in world["services"]:
        s.setdefault("logon", "LocalSystem")
    world["domain"].update(joined=True, name=m.DOMAIN, netbios=m.NETBIOS)
    noise(win, console)
    return world, win


def noise(win: dict, host: str) -> None:
    """Ordinary background events so the log is not just the answer."""
    t = win["clock"]
    m.add_event(win, host, "System", 7036, "Information", "Service Control Manager", "The Windows Time service entered the running state.", ts=t - 9 * 3600)
    m.add_event(win, host, "System", 10016, "Warning", "Microsoft-Windows-DistributedCOM",
                "The application-specific permission settings do not grant Local Activation permission for the COM Server application with CLSID {D63B10C5-BB46-4990-A94F-E40B9D520160}.", ts=t - 7 * 3600)
    m.add_event(win, host, "System", 7036, "Information", "Service Control Manager", "The Print Spooler service entered the running state.", ts=t - 5 * 3600)
    m.add_event(win, host, "Application", 1001, "Information", "Windows Error Reporting", "Fault bucket , type 0\nEvent Name: WindowsUpdateFailure3 (resolved)", ts=t - 4 * 3600)
    m.add_event(win, host, "Security", 4624, "Information", "Microsoft-Windows-Security-Auditing",
                "An account was successfully logged on.\n\nLogon Type:\t\t3\nNew Logon:\n\tAccount Name:\t\tadministrator\n\tAccount Domain:\t\tCORP", ts=t - 2 * 3600)


def add_user(world: dict, sam: str, display: str, groups: list[str] | None = None, **kw) -> dict:
    from .windows_engine import _user
    groups = list(groups or ["Domain Users"])
    if "Domain Users" not in groups:
        groups.append("Domain Users")
    u = _user(sam, display=display, group=groups[0], groups=groups, enabled=kw.pop("enabled", True), locked=kw.pop("locked", False))
    u.update({"pwd_last_set": kw.pop("pwd_last_set", world["win"]["clock"] - 20 * m.DAY), "password_never_expires": kw.pop("password_never_expires", False),
              "account_expires": kw.pop("account_expires", 0), "bad_logon_count": 0, "lockout_time": kw.pop("lockout_time", 0), "upn": f"{sam}@{m.DOMAIN}"})
    u.update(kw)
    for i, x in enumerate(world["ad"]["users"]):
        if x["name"].lower() == sam.lower():
            world["ad"]["users"][i] = u
            return u
    world["ad"]["users"].append(u)
    return u


def add_gpo(world: dict, gid: str, name: str, links: list[str], settings: dict[str, str], *, perms: list[tuple] | None = None, order: int = 1,
            enforced: bool = False) -> dict:
    gp = world.setdefault("group_policy", {"forest": m.DOMAIN, "containers": [], "gpos": []})
    g = {"id": gid, "name": name, "status": "Enabled", "links": list(links), "enforced": enforced, "link_order": order, "link_enabled": True,
         "settings": [{"key": k, "value": v, "enabled": True, "category": "Computer Configuration", "scope": "computer"} for k, v in settings.items()],
         "permissions": [{"principal": p, "type": t, "level": lv} for (p, t, lv) in (perms or [("Authenticated Users", "Group", "GpoApply"), ("Domain Admins", "Group", "GpoEditDeleteModifySecurity")])]}
    gp["gpos"].append(g)
    return g


def add_file(win: dict, host: str, path: str, size: int, age_days: float = 0, **extra) -> None:
    win["hosts"][host]["fs"][path] = {"type": "file", "size": int(size), "mtime": win["clock"] - age_days * m.DAY, **extra}


def add_dir(win: dict, host: str, path: str) -> None:
    win["hosts"][host]["fs"][path] = {"type": "dir", "size": 0, "mtime": win["clock"] - 60 * m.DAY}


def lab_task_results(state: dict, slug: str):
    return LABS.task_results(state, slug)
