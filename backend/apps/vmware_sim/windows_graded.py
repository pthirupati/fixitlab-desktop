"""Engine hooks for graded Windows labs: the console action gate and the PowerShell runner.

In a graded lab every state change goes through the model (`windows_model`) with the rules Windows applies, whether it
arrives from the PowerShell console (`powershell` action) or from a GUI console (ADUC, Services, Event Viewer). Legacy
one-click verbs that change state without the work (retry an update, flip a GPO, add a DNS record from a dialog, ...) are
refused with a message saying where to do the work.
"""

from __future__ import annotations

from . import windows_model as m
from .windows_ps import PSError, execute

GRADED_REFUSAL = ("This lab is graded on the real configuration of the server. This console action changes state without the "
                  "real work, so it is disabled here: do it from the PowerShell console (or the console that really owns it).")

# Session/UI plumbing that never touches a graded fault.
PASS_THROUGH = {"login", "sign_in", "lock", "unlock", "unlock_session", "disconnect_rdp", "disconnect_session", "logout", "sign_out",
                "check_updates", "scan_updates", "scan_devices", "refresh_devices", "sccm_open_software_center"}


def _load() -> None:
    from . import windows_ps_cmds, windows_ps_roles, windows_ps_util, windows_ps_sys, windows_ps_ops, windows_ps_host, windows_ps_dir  # noqa: F401  (registers cmdlets)
    from . import windows_product  # noqa: F401  (labs and their cmdlets)


def run_ps(world: dict, line: str, host: str | None = None) -> dict:
    """Run a console line; time moves, and things that happen by themselves (lockouts, DHCP leases) are settled."""
    _load()
    win = world["win"]
    res = execute(world, line, host)
    m.advance(win, 30)
    m.settle(world)
    res["cwd"] = win["cwd"]
    res["prompt"] = prompt(world)
    ev = win.pop("ui_event", None)
    if ev:
        res["ui_event"] = ev
    return res


def query_objects(world: dict, line: str, host: str | None = None) -> dict:
    """Read data for a GUI console through the same cmdlets the PowerShell console uses (no time passes, nothing is printed)."""
    _load()
    from .windows_ps import execute_objects
    res = execute_objects(world, line, host)
    res["prompt"] = prompt(world)
    return res


def prompt(world: dict) -> str:
    win = world["win"]
    return f"PS {win['cwd']}> "


def _svc_action(world: dict, act: str, payload: dict) -> dict:
    from .windows_ps import Ctx
    from .windows_ps_cmds import start_service, stop_service
    win = world["win"]
    ctx = Ctx(world, win["console"])
    name = payload.get("service") or payload.get("name")
    s = m.find_service(world, ctx.host, name)
    if not s:
        return {"ok": False, "error": f"Cannot find any service with service name '{name}'."}
    try:
        if act == "start_service":
            start_service(ctx, ctx.host, s)
        elif act == "stop_service":
            stop_service(ctx, ctx.host, s, False)
        elif act == "restart_service":
            stop_service(ctx, ctx.host, s, True)
            start_service(ctx, ctx.host, s)
        else:
            st = (payload.get("startup") or payload.get("startup_type") or "").lower()
            if st not in ("automatic", "automatic-delayed", "manual", "disabled"):
                return {"ok": False, "error": "Startup type must be automatic, automatic-delayed, manual or disabled"}
            s["startup"] = st
    except PSError as e:
        return {"ok": False, "error": e.message}
    m.advance(win, 30)
    m.settle(world)
    return {"ok": True, "message": f"{act.replace('_', ' ')}: {s['display']}"}


def handle(world: dict, state: dict, act: str, payload: dict) -> dict | None:
    """Return a result for a graded session, or None to let the legacy dispatcher handle plumbing actions."""
    _load()
    win = world["win"]
    m.settle(world)
    if act in PASS_THROUGH:
        return None
    if act in ("powershell", "run_command", "ps"):
        line = str(payload.get("command") or "")
        if not line.strip():
            return {"ok": True, "message": "", "stdout": "", "stderr": "", "rc": 0, "cwd": win["cwd"], "prompt": prompt(world)}
        res = run_ps(world, line, payload.get("host"))
        res["message"] = res["stdout"] or res["stderr"]
        return res
    if act == "gui_query":
        line = str(payload.get("command") or "")
        res = query_objects(world, line, payload.get("host"))
        res["message"] = res.get("stderr") or ""
        return res
    if act in ("power", "restart", "shutdown", "power_on", "restart_computer", "stop_computer"):
        from . import windows_boot as wb
        mode = payload.get("mode") or {"restart_computer": "restart", "stop_computer": "shutdown"}.get(act, act)
        host = win["console"]
        h = m.host_obj(win, host)
        if mode == "power_on":
            if not h.get("powered_off"):
                return {"ok": True, "message": "The server is already on."}
            h["powered_off"] = False
            wb.reboot_host(world, host, skip_shutdown=True)
            m.advance(win, 1)
            m.settle(world)
            return {"ok": True, "message": "Powered on."}
        if h.get("powered_off"):
            return {"ok": False, "error": "The server is powered off."}
        wb.reboot_host(world, host, shutdown_only=(mode == "shutdown"))
        m.settle(world)
        return {"ok": True, "message": "Shutting down." if mode == "shutdown" else "Restarting.", "ui_event": {"type": "powered_off" if mode == "shutdown" else "reboot", "host": host}}
    if act in ("unlock_ad_user", "unlock_user", "unlock_account"):
        u = m.find_user(world, payload.get("user") or payload.get("name"))
        if not u:
            return {"ok": False, "error": "User not found"}
        m.unlock_user(world, u["name"])
        m.advance(win, 30)
        m.settle(world)
        return {"ok": True, "message": f"Unlocked {u['name']}. If something is still sending the old password the account will lock again."}
    if act in ("enable_ad_user", "enable_user", "disable_ad_user", "disable_user"):
        u = m.find_user(world, payload.get("user") or payload.get("name"))
        if not u:
            return {"ok": False, "error": "User not found"}
        u["enabled"] = act.startswith("enable")
        m.advance(win, 30)
        m.settle(world)
        return {"ok": True, "message": f"{'Enabled' if u['enabled'] else 'Disabled'} {u['name']}"}
    if act in ("reset_password", "reset_ad_password"):
        u = m.find_user(world, payload.get("user") or payload.get("name"))
        if not u:
            return {"ok": False, "error": "User not found"}
        u["pwd_last_set"] = win["clock"]
        u["must_change_pw"] = bool(payload.get("must_change_pw", True))
        if payload.get("unlock"):
            m.unlock_user(world, u["name"])
        m.advance(win, 30)
        m.settle(world)
        return {"ok": True, "message": f"Reset password for {u['name']}. This does not unlock the account unless you also unlock it."}
    if act in ("add_user_to_group", "add_to_group", "remove_user_from_group", "remove_from_group"):
        u = m.find_user(world, payload.get("user") or payload.get("name"))
        group = payload.get("group")
        if not u or not any(g["name"].lower() == (group or "").lower() for g in world["ad"]["groups"]):
            return {"ok": False, "error": "User or group not found"}
        canon = next(g["name"] for g in world["ad"]["groups"] if g["name"].lower() == group.lower())
        if act.startswith("add"):
            if canon not in u["groups"]:
                u["groups"].append(canon)
        else:
            u["groups"] = [g for g in u["groups"] if g.lower() != canon.lower()]
        m.advance(win, 30)
        m.settle(world)
        return {"ok": True, "message": f"{act.split('_')[0].title()} {u['name']} / {canon}"}
    if act in ("start_service", "stop_service", "restart_service", "set_startup", "set_service_startup"):
        return _svc_action(world, act, payload)
    if act == "view_event_log":
        log = payload.get("log") or ""
        h = m.host_obj(win, win["console"])
        if log not in h["events"]:
            return {"ok": False, "error": f"The event log '{log}' does not exist."}
        ids = sorted({str(e["id"]) for e in h["events"][log]})
        m.record_evidence(win, "event", host=win["console"], log=log, ids=",".join(ids), count=len(h["events"][log]))
        return {"ok": True, "message": ""}
    if act == "clear_event_log":
        from .windows_ps import Ctx
        from .windows_ps_cmds import clear_log
        ctx = Ctx(world, win["console"])
        log = payload.get("log") or "Application"
        if log not in m.host_obj(win, win["console"])["events"]:
            return {"ok": False, "error": f"The event log '{log}' does not exist."}
        clear_log(ctx, win["console"], log)
        return {"ok": True, "message": f"Cleared the {log} log (no copy was saved)."}
    return {"ok": False, "error": GRADED_REFUSAL, "refused": True}


def events_for_ui(world: dict) -> dict:
    """The console host's event logs in the shape the Event Viewer component renders."""
    win = world["win"]
    host = win["console"]
    h = m.host_obj(win, host)
    out = {}
    for log, evs in h["events"].items():
        rows = []
        for e in sorted(evs, key=lambda x: x["ts"], reverse=True)[:200]:
            rows.append({"id": e["id"], "level": e["level"], "src": e["source"], "time": m.iso(e["ts"]).replace("T", " ").replace("Z", ""), "msg": e["msg"], "log": log,
                         "recordId": e.get("rid", 0), "computer": f"{host}.{m.DOMAIN}", "kw": "Audit Success" if log == "Security" else "Classic",
                         "task": "None"})
        out[log] = rows
    return out


def ui_block(world: dict) -> dict:
    win = world["win"]
    return {"console_host": win["console"], "cwd": win["cwd"], "prompt": prompt(world), "events": events_for_ui(world), "clock": m.iso(win["clock"]),
            "hosts": sorted(win["hosts"].keys())}
