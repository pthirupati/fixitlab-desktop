"""Directory, name-resolution, time and update-infrastructure cmdlets for the graded Windows console: Group Policy registry settings, SPNs and Kerberos
tickets, the Windows Time service, AD replication and FSMO roles, DNS forwarders, AD computer accounts and nested groups, IIS application-pool identities,
DHCP options and client renewal, File Server Resource Manager quotas, and WSUS client reporting.

Each family follows the rule Windows applies; layouts are simplified and every limitation is stated in the lab that uses it.
"""

from __future__ import annotations

import fnmatch
import hashlib
import re

from . import windows_boot as wb
from . import windows_model as m
from . import windows_sys as ws
from . import windows_ps_host  # noqa: F401  (registers the host cmdlets this module builds on)
from .windows_ps import CMDLETS, EXTERNALS, PSDate, PSDateTime, PSError, VIEWS, Ctx, _prop, cmdlet, external, text
from .windows_ps_cmds import SERVICE_START_HOOKS, PSSize, _host, _obj, _items
from .windows_ps_script import to_str, unwrap
from .windows_ps_roles import (AD, DNSM, DHCP, _ad, _group, _need_user, _dn, _ous, _guid, _dhcp, _dns_host, _zone, _need_module, _timespan)

GB = 1 << 30


def pw_hash(value: str) -> str:
    return hashlib.sha1(("pw|" + value).encode()).hexdigest()[:16]


# ═════ Group Policy registry settings ════════════════════════════════════════════

def _gpo_by_name(ctx: Ctx, name: str, cmd: str) -> dict:
    gp = ctx.world.get("group_policy", {})
    g = next((x for x in gp.get("gpos", []) if x["name"].lower() == (name or "").lower()), None)
    if not g:
        raise PSError(f"{cmd} : The GPO '{name}' was not found in the domain {m.DOMAIN}. (Exception from HRESULT: 0x80072030)", cmd, "ObjectNotFound", "GpoWithNameNotFound")
    return g


def _gp_module(ctx: Ctx, cmd: str) -> None:
    _need_module(ctx, "GroupPolicy", cmd)


def _hive_path(key: str) -> str:
    k = key.replace("/", "\\")
    k = re.sub(r"^HKEY_LOCAL_MACHINE", "HKLM", k, flags=re.I)
    k = re.sub(r"^HKLM:?", "HKLM:", k, flags=re.I)
    k = re.sub(r"^HKEY_CURRENT_USER", "HKCU", k, flags=re.I)
    k = re.sub(r"^HKCU:?", "HKCU:", k, flags=re.I)
    return k


@cmdlet("Set-GPRegistryValue", {"Name": "str", "Key": "str", "ValueName": "str", "Type": "str", "Value": "any"}, [], mandatory=["Name", "Key", "ValueName"], mutating=True, module="GroupPolicy")
def _set_gprv(ctx, a):
    _gp_module(ctx, "Set-GPRegistryValue")
    g = _gpo_by_name(ctx, a["name"], "Set-GPRegistryValue")
    typ = (a.get("type") or "String")
    if typ.lower() not in ("string", "dword", "expandstring", "multistring", "qword", "binary"):
        raise PSError(f"Cannot validate argument on parameter 'Type'. The argument \"{typ}\" does not belong to the set \"String,ExpandString,Binary,DWord,MultiString,QWord\".", "Set-GPRegistryValue", "InvalidData")
    val = a.get("value")
    if typ.lower() in ("dword", "qword"):
        try:
            val = int(val)
        except (TypeError, ValueError):
            raise PSError("Cannot convert the value to type System.Int32.", "Set-GPRegistryValue", "InvalidArgument")
    path = _hive_path(a["key"])
    full = f"{path}\\{a['valuename']}"
    st = next((s for s in g["settings"] if s.get("reg") and s["key"].lower() == full.lower()), None)
    if st is None:
        st = {"key": full, "value": val, "enabled": True, "category": "Administrative Templates", "scope": "computer", "reg": {"path": path, "name": a["valuename"], "type": {"dword": "DWord", "qword": "QWord"}.get(typ.lower(), "String")}}
        g["settings"].append(st)
    st["value"] = val
    ctx.win.setdefault("gpo_changes", []).append({"gpo": g["name"], "key": full.lower(), "value": val})
    return [_obj("GPRegistryValue", PolicyState="Set", Hive="LocalMachine", KeyPath=path.replace("HKLM:\\", ""), ValueName=a["valuename"], Type=typ, Value=val, _cols=["PolicyState", "KeyPath", "ValueName", "Type", "Value"])]


@cmdlet("Get-GPRegistryValue", {"Name": "str", "Key": "str", "ValueName": "str"}, [], mandatory=["Name", "Key"], module="GroupPolicy")
def _get_gprv(ctx, a):
    _gp_module(ctx, "Get-GPRegistryValue")
    g = _gpo_by_name(ctx, a["name"], "Get-GPRegistryValue")
    path = _hive_path(a["key"]).lower()
    out = []
    for s in g["settings"]:
        reg = s.get("reg")
        if reg and reg["path"].lower() == path and (not a.get("valuename") or reg["name"].lower() == a["valuename"].lower()):
            out.append(_obj("GPRegistryValue", PolicyState="Set", KeyPath=reg["path"].replace("HKLM:\\", ""), ValueName=reg["name"], Type=reg["type"], Value=s["value"], _cols=["PolicyState", "KeyPath", "ValueName", "Type", "Value"]))
    if not out:
        raise PSError(f"Get-GPRegistryValue : The registry setting '{a.get('valuename') or a['key']}' is not configured in the GPO '{g['name']}'.", "Get-GPRegistryValue", "ObjectNotFound")
    m.record_evidence(ctx.win, "gpo_regvalue", gpo=g["name"].lower())
    return out


VIEWS["GPRegistryValue"] = ("list", ["PolicyState", "KeyPath", "ValueName", "Type", "Value"])


# ═════ SPNs and Kerberos tickets ═════════════════════════════════════════════════

def _spn_accounts(ctx: Ctx, spn: str) -> list[str]:
    out = []
    for u in ctx.world["ad"]["users"]:
        if spn.lower() in [x.lower() for x in u.get("spns", [])]:
            out.append(u["name"])
    for c, comp in ctx.win["computers"].items():
        if spn.lower() in [x.lower() for x in comp.get("spns", [])]:
            out.append(c + "$")
    return out


def _all_spns(ctx: Ctx) -> dict[str, list[str]]:
    d: dict[str, list[str]] = {}
    for u in ctx.world["ad"]["users"]:
        for s in u.get("spns", []):
            d.setdefault(s.lower(), []).append(u["name"])
    for c, comp in ctx.win["computers"].items():
        for s in comp.get("spns", []):
            d.setdefault(s.lower(), []).append(c + "$")
    return d


def _acct(ctx: Ctx, name: str):
    n = name.split("\\")[-1]
    if n.endswith("$"):
        c = ctx.win["computers"].get(n[:-1]) or next((v for k, v in ctx.win["computers"].items() if k.lower() == n[:-1].lower()), None)
        return c, n
    return m.find_user(ctx.world, n), n


@external("setspn", "setspn.exe")
def _setspn(ctx, args):
    low = [x.lower() for x in args]
    if not args:
        return "Usage:\n  setspn [modifiers switch] [accountname]\nSwitches:\n  -L = list SPNs registered to the target account\n  -Q = query for existence of SPN\n  -X = search for duplicate SPNs\n  -D = delete SPN\n  -S = add SPN after verifying no duplicates exist"
    if low[0] in ("-x", "/x"):
        dup = {s: a for s, a in _all_spns(ctx).items() if len(a) > 1}
        m.record_evidence(ctx.win, "spn_query", what="duplicates")
        lines = ["Checking domain DC=corp,DC=fixitlab,DC=local", ""]
        for s, accts in dup.items():
            lines.append(f"{s} is registered on these accounts:")
            lines += [f"        CN={a},CN=Users,{m.BASE_DN}" for a in accts]
            lines.append("")
        lines.append(f"found {len(dup)} group of duplicate SPNs." if dup else "No duplicate SPNs found.")
        return "\n".join(lines)
    if low[0] in ("-q", "/q"):
        spn = args[1] if len(args) > 1 else ""
        accts = _spn_accounts(ctx, spn)
        m.record_evidence(ctx.win, "spn_query", what=spn.lower())
        if not accts:
            return f"Checking domain DC=corp,DC=fixitlab,DC=local\n\nNo such SPN found."
        return "Checking domain DC=corp,DC=fixitlab,DC=local\n" + "\n".join(f"CN={a},CN=Users,{m.BASE_DN}\n        {spn}" for a in accts) + f"\n\nExisting SPN found!"
    if low[0] in ("-l", "/l"):
        who = args[1] if len(args) > 1 else ""
        obj, n = _acct(ctx, who)
        if obj is None:
            return f"Cannot find account {who}"
        m.record_evidence(ctx.win, "spn_query", what="list:" + n.lower())
        spns = obj.get("spns", [])
        return f"Registered ServicePrincipalNames for CN={n},CN=Users,{m.BASE_DN}:\n" + ("\n".join(f"        {s}" for s in spns) if spns else "        (none)")
    if low[0] in ("-d", "/d"):
        if len(args) < 3:
            return "Usage: setspn -D <spn> <accountname>"
        obj, n = _acct(ctx, args[2])
        if obj is None:
            return f"Cannot find account {args[2]}"
        spns = obj.get("spns", [])
        hit = next((s for s in spns if s.lower() == args[1].lower()), None)
        if hit is None:
            return f"Checking domain DC=corp,DC=fixitlab,DC=local\nCN={n},CN=Users,{m.BASE_DN}\n        SPN {args[1]} not found!"
        spns.remove(hit)
        ctx.mutated = True
        ctx.win.setdefault("spn_changes", []).append({"account": n.lower(), "removed": hit.lower(), "at": ctx.win["clock"]})
        return f"Registering ServicePrincipalNames for CN={n},CN=Users,{m.BASE_DN}\nDeleted SPN: {hit}\nUpdated object"
    if low[0] in ("-s", "/s", "-a", "/a"):
        if len(args) < 3:
            return "Usage: setspn -S <spn> <accountname>"
        obj, n = _acct(ctx, args[2])
        if obj is None:
            return f"Cannot find account {args[2]}"
        if low[0] in ("-s", "/s") and _spn_accounts(ctx, args[1]):
            return f"Checking domain DC=corp,DC=fixitlab,DC=local\n\nDuplicate SPN found, aborting operation!"
        obj.setdefault("spns", []).append(args[1])
        ctx.mutated = True
        ctx.win.setdefault("spn_changes", []).append({"account": n.lower(), "added": args[1].lower(), "at": ctx.win["clock"]})
        return f"Registering ServicePrincipalNames for CN={n},CN=Users,{m.BASE_DN}\n        {args[1]}\nUpdated object"
    return "setspn: this lab console supports -L, -Q, -X, -D, -S and -A."


@external("klist", "klist.exe")
def _klist(ctx, args):
    low = [x.lower() for x in args]
    h = m.host_obj(ctx.win, ctx.host)
    if low[:1] == ["purge"]:
        h["tickets"] = []
        ctx.mutated = True
        return "Current LogonId is 0:0x3e7a1\n        Deleting all tickets:\n        Ticket(s) purged!"
    if low[:1] == ["get"] and len(args) > 1:
        spn = args[1]
        off = abs(h.get("time_offset", 0))
        if off > 300:
            m.record_evidence(ctx.win, "klist_get", host=ctx.host, spn=spn.lower(), ok=False, why="skew")
            return "Current LogonId is 0:0x3e7a1\n\nError calling API LsaCallAuthenticationPackage (GetTicket substatus): 0xc0000133\n\nklist failed with 0xc0000133/-1073741517: The time at the Primary Domain Controller is different than the time at the Backup Domain Controller or member server by too large an amount."
        accts = _spn_accounts(ctx, spn)
        if len(accts) > 1:
            m.record_evidence(ctx.win, "klist_get", host=ctx.host, spn=spn.lower(), ok=False, why="duplicate")
            return ("Current LogonId is 0:0x3e7a1\n\nError calling API LsaCallAuthenticationPackage (GetTicket substatus): 0xc000018b\n\nklist failed: the KDC found more than one account registered with the SPN "
                    f"{spn} ({', '.join(accts)}) and cannot issue a ticket.")
        host_part = spn.split("/", 1)[-1].split(".")[0].split(":")[0]
        if not accts and not m.host_name(ctx.win, host_part):
            m.record_evidence(ctx.win, "klist_get", host=ctx.host, spn=spn.lower(), ok=False, why="unknown")
            return f"Current LogonId is 0:0x3e7a1\n\nError calling API LsaCallAuthenticationPackage (GetTicket substatus): 0xc000018b\n\nklist failed with 0xc000018b/-1073741429: the specified SPN {spn} is not registered."
        m.record_evidence(ctx.win, "klist_get", host=ctx.host, spn=spn.lower(), ok=True, why="")
        h.setdefault("tickets", []).append(spn)
        return f"Current LogonId is 0:0x3e7a1\n\nA ticket to {spn} has been retrieved successfully.\n\nCached Tickets: ({len(h['tickets']) + 1})"
    tk = ["krbtgt/CORP.FIXITLAB.LOCAL"] + list(h.get("tickets", []))
    lines = ["", "Current LogonId is 0:0x3e7a1", "", f"Cached Tickets: ({len(tk)})", ""]
    for i, t in enumerate(tk):
        lines += [f"#{i}>\tClient: administrator @ CORP.FIXITLAB.LOCAL", f"\tServer: {t} @ CORP.FIXITLAB.LOCAL", "\tKerbTicket Encryption Type: AES-256-CTS-HMAC-SHA1-96", ""]
    return "\n".join(lines)


# ═════ Windows Time ══════════════════════════════════════════════════════════════

W32 = "HKLM:\\SYSTEM\\CurrentControlSet\\Services\\W32Time\\Parameters"
W32CFG = "HKLM:\\SYSTEM\\CurrentControlSet\\Services\\W32Time\\Config"


def w32_type(ctx: Ctx, host: str) -> str:
    win = ctx.win
    t = ws.reg_get(win, host, W32, "Type") if ws.reg_has(win, host, W32, "Type") else None
    if t is None:
        return "NT5DS" if m.host_obj(win, host).get("kind") != "dc" else "NT5DS"
    return t


def _source(ctx: Ctx, host: str) -> str:
    h = m.host_obj(ctx.win, host)
    t = w32_type(ctx, host)
    if t == "NT5DS":
        pdc = _fsmo(ctx)["PDCEmulator"]
        return "Free-running System Clock" if host == pdc else f"{pdc}.{m.DOMAIN}"
    if t == "NoSync":
        return "Local CMOS Clock"
    peers = (ws.reg_get(ctx.win, host, W32, "NtpServer") or "").split()
    return peers[0].split(",")[0] if peers else "Local CMOS Clock"


@external("w32tm", "w32tm.exe")
def _w32tm(ctx, args):
    low = [x.lower() for x in args]
    host = ctx.host
    win = ctx.win
    h = m.host_obj(win, host)
    svc = m.find_service(ctx.world, host, "W32Time")
    if not args:
        return "w32tm [/? | /register | /unregister ]\n  /query /status | /source | /configuration | /peers\n  /resync [/force]   /config /update ...   /stripchart /computer:<target> /samples:<n> /dataonly"
    if low[0] == "/query":
        m.record_evidence(win, "w32tm_query", host=host)
        if svc is not None and svc["status"] != "running":
            return "The following error occurred: The service has not been started. (0x80070426)"
        off = h.get("time_offset", 0)
        t = w32_type(ctx, host)
        if "/status" in low:
            synced = t != "NoSync"
            return (f"Leap Indicator: {0 if synced else 3}({'no warning' if synced else 'not synchronized'})\nStratum: {3 if synced else 0} ({'secondary reference - syncd by (S)NTP' if synced else 'unspecified'})\n"
                    f"Precision: -23 (119.209ns per tick)\nRoot Delay: 0.0010000s\nRoot Dispersion: 0.0100000s\nReferenceId: 0x0A00010A (source IP:  10.0.1.10)\n"
                    f"Last Successful Sync Time: {m.human(h.get('last_sync', win['clock'] - 3 * 86400))}\nSource: {_source(ctx, host)}\nPoll Interval: 10 (1024s)\nPhase Offset: {off:+.7f}s")
        if "/source" in low:
            return _source(ctx, host)
        if "/configuration" in low:
            return (f"[Configuration]\n\nEventLogFlags: 2 (Local)\nAnnounceFlags: {ws.reg_get(win, host, W32CFG, 'AnnounceFlags') or 10} (Local)\nMaxPosPhaseCorrection: 172800 (Local)\n\n"
                    f"[TimeProviders]\n\nNtpClient (Local)\n    Enabled: 1 (Local)\n    NtpServer: {ws.reg_get(win, host, W32, 'NtpServer') or 'time.windows.com,0x9'} (Local)\n    Type: {t} (Local)")
        return "w32tm /query supports /status, /source and /configuration in this lab console."
    if low[0] == "/stripchart":
        mm = next((x for x in low if x.startswith("/computer:")), None)
        target = args[low.index(mm)].split(":", 1)[1] if mm else "DC01"
        hn = m.host_name(win, target)
        if not hn:
            return f"Tracking {target} [{target}].\nThe current time is {m.human(win['clock'])}.\nError: 0x80072AF9 (The host could not be resolved)"
        off = h.get("time_offset", 0) - m.host_obj(win, hn).get("time_offset", 0)
        n = 3
        for x in low:
            if x.startswith("/samples:"):
                n = int(x.split(":")[1])
        m.record_evidence(win, "w32tm_query", host=host)
        lines = [f"Tracking {target} [{m.host_obj(win, hn)['ip']}:123].", f"The current time is {m.human(win['clock'])}.", ""]
        for i in range(n):
            lines.append(f"{m.human(win['clock'] + i * 2).split(' ', 1)[1]}, {off:+.7f}s" if "/dataonly" in low else f"{m.human(win['clock'] + i * 2).split(' ', 1)[1]} d:+00.0003{i}s o:{off:+.7f}s")
        return "\n".join(lines)
    if low[0] == "/config":
        opts = {}
        for x in args[1:]:
            if x.lower().startswith("/manualpeerlist:"):
                opts["peers"] = x.split(":", 1)[1].strip("\"")
            elif x.lower().startswith("/syncfromflags:"):
                opts["flags"] = x.split(":", 1)[1].lower()
            elif x.lower().startswith("/reliable:"):
                opts["reliable"] = x.split(":", 1)[1].lower()
        if not opts and "/update" not in low:
            return "The parameter is incorrect. (0x80070057)"
        if "peers" in opts:
            ws.reg_set(win, host, W32, "NtpServer", opts["peers"] if "," in opts["peers"] else opts["peers"] + ",0x8", "String")
        if "flags" in opts:
            t = {"domhier": "NT5DS", "manual": "NTP", "all": "AllSync", "no": "NoSync"}.get(opts["flags"].split(",")[0])
            if not t:
                return "The parameter is incorrect. (0x80070057)"
            ws.reg_set(win, host, W32, "Type", t, "String")
        if "reliable" in opts:
            ws.reg_set(win, host, W32CFG, "AnnounceFlags", 5 if opts["reliable"] == "yes" else 10, "DWord")
        ctx.mutated = True
        win.setdefault("w32_changes", []).append({"host": host, **opts})
        return "The command completed successfully."
    if low[0] == "/resync":
        if svc is not None and svc["status"] != "running":
            return "The following error occurred: The service has not been started. (0x80070426)"
        m.record_evidence(win, "w32tm_resync", host=host)
        t = w32_type(ctx, host)
        if t == "NoSync":
            return "Sending resync command to local computer\nThe computer did not resync because no time data was available."
        if t == "NTP":
            peers = (ws.reg_get(win, host, W32, "NtpServer") or "")
            if not peers.split(",")[0] or not any(p.split(",")[0] in win.get("ntp_ok", []) for p in peers.split()):
                return "Sending resync command to local computer\nThe computer did not resync because no time data was available."
        h["time_offset"] = 0
        h["last_sync"] = win["clock"]
        ctx.mutated = True
        return "Sending resync command to local computer\nThe command completed successfully."
    return "w32tm: this lab console supports /query, /config, /resync and /stripchart."


@cmdlet("Set-Date", {"Date": "str", "Adjust": "str"}, ["Date"], mutating=True)
def _set_date(ctx, a):
    raise PSError("Set-Date : Changing the clock by hand is not allowed in this lab; fix the time source instead (the domain hierarchy sets member clocks).", "Set-Date", "PermissionDenied")


# ═════ AD replication, DC locator, FSMO ══════════════════════════════════════════

MSDCS = f"_msdcs.{m.DOMAIN}"
DCGUID = {"DC01": "6a0f6c0a-1d3e-4a56-8a1d-0b9c1d2e3f41", "DC02": "b4c2e7a9-3d5f-4e1a-9b8c-7d6e5f4a3b21"}


def _repl_problem(ctx: Ctx, src: str, dst: str) -> tuple[int, str] | None:
    """(win32 error, text) when `dst` cannot replicate from `src`, else None."""
    win = ctx.win
    z = m.zone(win, MSDCS)
    has = bool(z and any(r["type"] == "CNAME" and r["name"].lower() == DCGUID[src] and r["data"].lower().startswith(src.lower()) for r in z["records"]))
    if not has:
        return 8524, "The DSA operation is unable to proceed because of a DNS lookup failure."
    h = m.host_obj(win, src)
    if not h.get("reachable", True):
        return 1722, "The RPC server is unavailable."
    return None


def _repl_state(ctx: Ctx) -> dict:
    st = ctx.win.setdefault("ad_repl", {"last_success": ctx.win["clock"] - 26 * 3600, "synced": False})
    return st


@external("repadmin", "repadmin.exe")
def _repadmin(ctx, args):
    low = [x.lower() for x in args]
    win = ctx.win
    if not args or low[0] not in ("/replsummary", "/replsum", "/showrepl", "/syncall", "/showreps", "/queue"):
        return "repadmin: this lab console supports /replsummary, /showrepl and /syncall."
    prob = _repl_problem(ctx, "DC01", "DC02")
    st = _repl_state(ctx)
    delta = int(win["clock"] - st["last_success"])
    hh, rem = divmod(delta, 3600)
    mm_, ss = divmod(rem, 60)
    if low[0] in ("/replsummary", "/replsum"):
        m.record_evidence(win, "repadmin", what="replsummary", ok=prob is None)
        fails, err = (1, f" ({prob[0]}) {prob[1]}") if prob else (0, "")
        d = f"{hh:d}h:{mm_:02d}m:{ss:02d}s" if prob else ":".join(["0h", "02m", "11s"])
        return ("Replication Summary Start Time: " + m.human(win["clock"]) + "\n\nBeginning data collection for replication summary, this may take awhile:\n  ......\n\n\n"
                f"Source DSA          largest delta    fails/total %%   error\n DC01                 {d:>14}    {fails} /   1  {100 * fails:3d}{err}\n\n\n"
                f"Destination DSA     largest delta    fails/total %%   error\n DC02                 {d:>14}    {fails} /   1  {100 * fails:3d}{err}\n")
    if low[0] in ("/showrepl", "/showreps"):
        m.record_evidence(win, "repadmin", what="showrepl", ok=prob is None)
        lines = ["Default-First-Site-Name\\DC02", "DSA Options: IS_GC", f"Site Options: (none)", f"DSA object GUID: {DCGUID['DC02']}", "DSA invocationID: 1e1d9a1c-7b83-41e0-a5de-9ab3c6a9e5b0", "",
                 "==== INBOUND NEIGHBORS ======================================", "", "DC=corp,DC=fixitlab,DC=local", f"    Default-First-Site-Name\\DC01 via RPC", f"        DSA object GUID: {DCGUID['DC01']}"]
        if prob:
            lines += [f"        Last attempt @ {m.human(win['clock'] - 600)} failed, result {prob[0]} (0x{prob[0]:x}):", f"            {prob[1]}", "        1 consecutive failure(s).",
                      f"        Last success @ {m.human(st['last_success'])}."]
        else:
            lines += [f"        Last attempt @ {m.human(win['clock'])} was successful."]
        return "\n".join(lines)
    # /syncall
    m.record_evidence(win, "repadmin", what="syncall", ok=prob is None)
    if prob:
        return ("Syncing all NCs held on DC01.\nSyncing partition: DC=corp,DC=fixitlab,DC=local\nCALLBACK MESSAGE: Error contacting server DC02 (network error): " + f"{prob[0]} (0x{prob[0]:x}):\n    {prob[1]}\n"
                "\nCALLBACK MESSAGE: SyncAll Finished.\n\nSyncAll terminated with errors.")
    st["last_success"] = win["clock"]
    st["synced"] = True
    ctx.mutated = True
    return ("Syncing all NCs held on DC01.\nSyncing partition: DC=corp,DC=fixitlab,DC=local\nCALLBACK MESSAGE: The following replication is in progress:\n    From: DC01\n    To  : DC02\n"
            "CALLBACK MESSAGE: The following replication completed successfully:\n    From: DC01\n    To  : DC02\nCALLBACK MESSAGE: SyncAll Finished.\n\nSyncAll terminated with no errors.")


def _register_dc_dns(ctx: Ctx, host: str, s=None) -> None:
    if host not in DCGUID:
        return
    z = m.zone(ctx.win, MSDCS)
    if z is None:
        return
    if not any(r["type"] == "CNAME" and r["name"].lower() == DCGUID[host] for r in z["records"]):
        z["records"].append({"name": DCGUID[host], "type": "CNAME", "data": f"{host.lower()}.{m.DOMAIN}.", "ttl": 600, "ts": 0})
        m.add_event(ctx.win, host, "System", 5781, "Information", "NETLOGON", f"Dynamic registration of the DNS records associated with DC {host} was successful.")


SERVICE_START_HOOKS["netlogon"] = lambda ctx, host, s: _register_dc_dns(ctx, host, s)


@external("nltest", "nltest.exe")
def _nltest(ctx, args):
    low = [x.lower() for x in args]
    host = ctx.host
    if not args:
        return "Usage: nltest [/OPTIONS]"
    if low[0] == "/dsregdns":
        _register_dc_dns(ctx, host)
        ctx.mutated = True
        return "Flags: 0\nConnection Status = 0 0x0 NERR_Success\nThe command completed successfully"
    if low[0].startswith("/dsgetdc") or low[0].startswith("/dclist"):
        dcs = [k for k, v in ctx.win["hosts"].items() if v.get("kind") == "dc"]
        return "\n".join([f"           DC: \\\\{dcs[0]}.{m.DOMAIN}", f"      Address: \\\\{m.host_obj(ctx.win, dcs[0])['ip']}", "     Dom Guid: 5f1c8f5e-2a6d-4b7b-9d1e-0e4c8b1a7f10", f"     Dom Name: {m.NETBIOS}",
                          f"  Forest Name: {m.DOMAIN}", " Dc Site Name: Default-First-Site-Name", "Our Site Name: Default-First-Site-Name", "The command completed successfully"])
    if low[0].startswith("/sc_query"):
        return f"Flags: 30 HAS_IP  HAS_TIMESERV\nTrusted DC Name \\\\DC01.{m.DOMAIN}\nTrusted DC Connection Status Status = 0 0x0 NERR_Success\nThe command completed successfully"
    return "nltest: this lab console supports /dsregdns, /dsgetdc:, /dclist: and /sc_query:."


@cmdlet("Add-DnsServerResourceRecordCName", {"ZoneName": "str", "Name": "str", "HostNameAlias": "str", "ComputerName": "str", "TimeToLive": "str"}, ["ZoneName", "Name", "HostNameAlias"],
        mandatory=["ZoneName", "Name", "HostNameAlias"], mutating=True, module=DNSM)
def _add_cname(ctx, a):
    host = _dns_host(ctx, a, "Add-DnsServerResourceRecordCName")
    z = _zone(ctx, host, a["zonename"], "Add-DnsServerResourceRecordCName")
    if any(r["name"].lower() == a["name"].lower() and r["type"] == "CNAME" for r in z["records"]):
        raise PSError(f"Failed to create the resource record '{a['name']}': a CNAME with this name already exists.", "Add-DnsServerResourceRecordCName", "ResourceExists", "WIN32 9711")
    z["records"].append({"name": a["name"], "type": "CNAME", "data": a["hostnamealias"], "ttl": 3600, "ts": 0})
    ctx.win.setdefault("dns_added", []).append({"name": a["name"], "data": a["hostnamealias"], "type": "CNAME"})
    return []


FSMO_ROLES = ["SchemaMaster", "DomainNamingMaster", "PDCEmulator", "RIDMaster", "InfrastructureMaster"]


def _fsmo(ctx: Ctx) -> dict:
    return ctx.win.setdefault("fsmo", {r: "DC01" for r in FSMO_ROLES})


@external("netdom", "netdom.exe")
def _netdom(ctx, args):
    low = [x.lower() for x in args]
    if low[:2] == ["query", "fsmo"]:
        f = _fsmo(ctx)
        m.record_evidence(ctx.win, "fsmo_query", host=ctx.host)
        names = {"SchemaMaster": "Schema master", "DomainNamingMaster": "Domain naming master", "PDCEmulator": "PDC", "RIDMaster": "RID pool manager", "InfrastructureMaster": "Infrastructure master"}
        return "\n".join(f"{names[r]:<24}{f[r].lower()}.{m.DOMAIN}" for r in FSMO_ROLES) + "\nThe command completed successfully."
    return "netdom: this lab console supports: netdom query fsmo."


@cmdlet("Get-ADForest", {"Identity": "str", "Server": "str"}, [], module=AD)
def _get_forest(ctx, a):
    _ad(ctx, "Get-ADForest")
    f = _fsmo(ctx)
    m.record_evidence(ctx.win, "fsmo_query", host=ctx.host)
    return [_obj("ADForest", Name=m.DOMAIN, RootDomain=m.DOMAIN, SchemaMaster=f"{f['SchemaMaster']}.{m.DOMAIN}", DomainNamingMaster=f"{f['DomainNamingMaster']}.{m.DOMAIN}", ForestMode="Windows2016Forest",
                 GlobalCatalogs=[f"DC01.{m.DOMAIN}", f"DC02.{m.DOMAIN}"], _cols=["ApplicationPartitions", "Name", "RootDomain", "SchemaMaster", "DomainNamingMaster", "ForestMode", "GlobalCatalogs"])]


VIEWS["ADForest"] = ("list", ["Name", "RootDomain", "SchemaMaster", "DomainNamingMaster", "ForestMode", "GlobalCatalogs"])


@cmdlet("Get-ADDomain", {"Identity": "str", "Server": "str"}, [], module=AD)
def _get_domain(ctx, a):
    _ad(ctx, "Get-ADDomain")
    f = _fsmo(ctx)
    m.record_evidence(ctx.win, "fsmo_query", host=ctx.host)
    return [_obj("ADDomain", Name=m.NETBIOS, DNSRoot=m.DOMAIN, DistinguishedName=m.BASE_DN, DomainMode="Windows2016Domain", PDCEmulator=f"{f['PDCEmulator']}.{m.DOMAIN}", RIDMaster=f"{f['RIDMaster']}.{m.DOMAIN}",
                 InfrastructureMaster=f"{f['InfrastructureMaster']}.{m.DOMAIN}", _cols=["Name", "DNSRoot", "DomainMode", "PDCEmulator", "RIDMaster", "InfrastructureMaster"])]


VIEWS["ADDomain"] = ("list", ["Name", "DNSRoot", "DomainMode", "PDCEmulator", "RIDMaster", "InfrastructureMaster"])

_ROLE_ALIAS = {"0": "PDCEmulator", "1": "RIDMaster", "2": "InfrastructureMaster", "3": "SchemaMaster", "4": "DomainNamingMaster", "pdcemulator": "PDCEmulator", "ridmaster": "RIDMaster",
               "infrastructuremaster": "InfrastructureMaster", "schemamaster": "SchemaMaster", "domainnamingmaster": "DomainNamingMaster", "pdc": "PDCEmulator", "rid": "RIDMaster",
               "infrastructure": "InfrastructureMaster", "schema": "SchemaMaster", "naming": "DomainNamingMaster"}


@cmdlet("Move-ADDirectoryServerOperationMasterRole", {"Identity": "str", "OperationMasterRole": "list", "Force": "sw", "Confirm": "bool", "Server": "str"}, ["Identity", "OperationMasterRole"],
        mandatory=["Identity", "OperationMasterRole"], mutating=True, module=AD)
def _move_role(ctx, a):
    _ad(ctx, "Move-ADDirectoryServerOperationMasterRole")
    tgt = m.host_name(ctx.win, a["identity"])
    if not tgt or m.host_obj(ctx.win, tgt).get("kind") != "dc":
        raise PSError(f"Move-ADDirectoryServerOperationMasterRole : Cannot find an object with identity: '{a['identity']}' under: '{m.BASE_DN}'.", "Move-ADDirectoryServerOperationMasterRole", "ObjectNotFound",
                      "ActiveDirectoryCmdlet:Microsoft.ActiveDirectory.Management.ADIdentityNotFoundException")
    f = _fsmo(ctx)
    roles = []
    for r in a["operationmasterrole"]:
        for part in str(r).split(","):
            key = _ROLE_ALIAS.get(part.strip().lower())
            if not key:
                raise PSError(f"Cannot validate argument on parameter 'OperationMasterRole'. The argument \"{part}\" does not belong to the set \"PDCEmulator,RIDMaster,InfrastructureMaster,SchemaMaster,DomainNamingMaster\".",
                              "Move-ADDirectoryServerOperationMasterRole", "InvalidData")
            roles.append(key)
    for r in roles:
        old = f[r]
        if not m.host_obj(ctx.win, old).get("reachable", True) and not a.get("force"):
            raise PSError(f"Move-ADDirectoryServerOperationMasterRole : The role owner {old} is not reachable; a transfer needs both servers online (use seizure only as a last resort).", "Move-ADDirectoryServerOperationMasterRole", "InvalidOperation")
        f[r] = tgt
        ctx.win.setdefault("fsmo_moves", []).append({"role": r, "from": old, "to": tgt, "seized": bool(a.get("force")), "at": ctx.win["clock"]})
        if r == "PDCEmulator" and old in ctx.win["hosts"]:
            # the previous PDC emulator stops being the authoritative time source and syncs from the domain hierarchy
            ws.reg_set(ctx.win, old, W32, "Type", "NT5DS", "String")
            ws.reg_set(ctx.win, old, W32CFG, "AnnounceFlags", 10, "DWord")
    return []


# ═════ DNS forwarders and recursion ══════════════════════════════════════════════

def _dnsd(ctx: Ctx, a: dict, cmd: str) -> dict:
    _dns_host(ctx, a, cmd)
    d = ctx.win["dns"]
    d.setdefault("forwarders", [])
    d.setdefault("recursion", True)
    return d


@cmdlet("Get-DnsServerForwarder", {"ComputerName": "str"}, [], module=DNSM)
def _get_fwd(ctx, a):
    d = _dnsd(ctx, a, "Get-DnsServerForwarder")
    m.record_evidence(ctx.win, "dns_forwarder_query")
    return [_obj("DnsServerForwarder", IPAddress=list(d["forwarders"]), Timeout=3, EnableReordering=True, UseRootHint=bool(d.get("use_root_hint")), ReorderedIPAddress=list(d["forwarders"]),
                 _cols=["UseRootHint", "Timeout", "EnableReordering", "IPAddress", "ReorderedIPAddress"])]


VIEWS["DnsServerForwarder"] = ("list", ["UseRootHint", "Timeout", "EnableReordering", "IPAddress", "ReorderedIPAddress"])


def _valid_fwd(ips: list[str], cmd: str) -> None:
    for ip in ips:
        if not m.valid_ip(ip):
            raise PSError(f"{cmd} : Cannot convert value \"{ip}\" to type \"System.Net.IPAddress\". Error: \"An invalid IP address was specified.\"", cmd, "InvalidArgument")


@cmdlet("Set-DnsServerForwarder", {"IPAddress": "list", "UseRootHint": "bool", "Timeout": "int", "ComputerName": "str", "PassThru": "sw"}, ["IPAddress"], mutating=True, module=DNSM)
def _set_fwd(ctx, a):
    d = _dnsd(ctx, a, "Set-DnsServerForwarder")
    if a.get("ipaddress") is not None:
        _valid_fwd(a["ipaddress"], "Set-DnsServerForwarder")
        d["forwarders"] = list(a["ipaddress"])
    if "useroothint" in a:
        d["use_root_hint"] = a["useroothint"]
    ctx.win.setdefault("dns_fwd_changes", []).append(list(d["forwarders"]))
    return []


@cmdlet("Add-DnsServerForwarder", {"IPAddress": "list", "ComputerName": "str"}, ["IPAddress"], mandatory=["IPAddress"], mutating=True, module=DNSM)
def _add_fwd(ctx, a):
    d = _dnsd(ctx, a, "Add-DnsServerForwarder")
    _valid_fwd(a["ipaddress"], "Add-DnsServerForwarder")
    for ip in a["ipaddress"]:
        if ip not in d["forwarders"]:
            d["forwarders"].append(ip)
    ctx.win.setdefault("dns_fwd_changes", []).append(list(d["forwarders"]))
    return []


@cmdlet("Remove-DnsServerForwarder", {"IPAddress": "list", "ComputerName": "str", "Force": "sw"}, ["IPAddress"], mandatory=["IPAddress"], mutating=True, module=DNSM)
def _rm_fwd(ctx, a):
    d = _dnsd(ctx, a, "Remove-DnsServerForwarder")
    for ip in a["ipaddress"]:
        if ip not in d["forwarders"]:
            raise PSError(f"Remove-DnsServerForwarder : The forwarder {ip} is not configured on this server.", "Remove-DnsServerForwarder", "ObjectNotFound")
        d["forwarders"].remove(ip)
    ctx.win.setdefault("dns_fwd_changes", []).append(list(d["forwarders"]))
    return []


@cmdlet("Get-DnsServerRecursion", {"ComputerName": "str"}, [], module=DNSM)
def _get_rec(ctx, a):
    d = _dnsd(ctx, a, "Get-DnsServerRecursion")
    m.record_evidence(ctx.win, "dns_forwarder_query")
    return [_obj("DnsServerRecursion", Enable=bool(d["recursion"]), AdditionalTimeout=4, RetryInterval=3, Timeout=8, SecureResponse=True, _cols=["Enable", "AdditionalTimeout", "RetryInterval", "Timeout", "SecureResponse"])]


VIEWS["DnsServerRecursion"] = ("list", ["Enable", "AdditionalTimeout", "RetryInterval", "Timeout", "SecureResponse"])


@cmdlet("Set-DnsServerRecursion", {"Enable": "bool", "ComputerName": "str"}, [], mutating=True, module=DNSM)
def _set_rec(ctx, a):
    d = _dnsd(ctx, a, "Set-DnsServerRecursion")
    if "enable" in a:
        d["recursion"] = a["enable"]
    ctx.win.setdefault("dns_fwd_changes", []).append({"recursion": d["recursion"]})
    return []


# ═════ AD computer accounts, nested groups ═══════════════════════════════════════

def _comp_obj(ctx: Ctx, name: str, c: dict, props: list[str]) -> dict:
    last = c.get("last_logon", ctx.win["clock"] - 2 * 3600)
    o = _obj("ADComputer", DNSHostName=f"{name}.{m.DOMAIN}", DistinguishedName=c["dn"], Enabled=c.get("enabled", True), Name=name, ObjectClass="computer", ObjectGUID=_guid("c-" + name),
             SamAccountName=name + "$", SID="S-1-5-21-1004336348-1177238915-682003330-" + str(2000 + len(name) * 7), UserPrincipalName="")
    cols = ["DistinguishedName", "DNSHostName", "Enabled", "Name", "ObjectClass", "ObjectGUID", "SamAccountName", "SID", "UserPrincipalName"]
    ext = {"LastLogonDate": PSDateTime(last), "Description": c.get("desc", ""), "OperatingSystem": c.get("os", "Windows 10 Enterprise"), "MemberOf": [f"CN={g},CN=Users,{m.BASE_DN}" for g in c.get("groups", [])],
           "PasswordLastSet": PSDateTime(last), "ServicePrincipalNames": list(c.get("spns", [])), "IPv4Address": (m.host_obj(ctx.win, name) or {}).get("ip", "")}
    for p in props:
        if p == "*":
            props = list(ext)
            break
    for p in props:
        k = next((x for x in ext if x.lower() == p.lower()), None)
        if k:
            o[k] = ext[k]
            if k not in cols:
                cols.append(k)
    o["_cols"] = cols
    return o


@cmdlet("Get-ADComputer", {"Identity": "str", "Properties": "list", "Filter": "any", "Server": "str", "SearchBase": "str"}, ["Identity"], module=AD)
def _get_adcomputer2(ctx, a):
    _ad(ctx, "Get-ADComputer")
    comps = ctx.win["computers"]
    props = a.get("properties") or []
    if a.get("identity"):
        n = a["identity"].rstrip("$")
        key = next((k for k in comps if k.lower() == n.lower()), None)
        if not key:
            raise PSError(f"Cannot find an object with identity: '{a['identity']}' under: '{m.BASE_DN}'.", "Get-ADComputer", "ObjectNotFound",
                          "ActiveDirectoryCmdlet:Microsoft.ActiveDirectory.Management.ADIdentityNotFoundException")
        m.record_evidence(ctx.win, "ad_computer", name=key.lower())
        return [_comp_obj(ctx, key, comps[key], props)]
    flt = a.get("filter")
    if flt is None:
        raise PSError("Get-ADComputer : Either -Identity or -Filter is required.", "Get-ADComputer", "InvalidArgument")
    expr = flt[1] if isinstance(flt, tuple) else str(flt)
    from .windows_ps_roles import _filter_expr
    from .windows_ps_util import block_value
    rows = [_comp_obj(ctx, k, v, ["LastLogonDate", "Description", "OperatingSystem"] + props) for k, v in comps.items()]
    if expr.strip() != "*":
        cond = _filter_expr(expr).replace("$_.", "$_.")
        rows = [r for r in rows if block_value(ctx, cond, r)]
    for r in rows:
        r["_cols"] = list(r["_cols"][:9]) + [p for p in props if p != "*" and p not in r["_cols"][:9]] if props else r["_cols"][:9]
    m.record_evidence(ctx.win, "ad_computer_filter", filter=expr.strip().lower())
    return rows


_old_search = CMDLETS["search-adaccount"].fn


@cmdlet("Search-ADAccount", {"LockedOut": "sw", "AccountDisabled": "sw", "AccountExpired": "sw", "PasswordExpired": "sw", "UsersOnly": "sw", "ComputersOnly": "sw", "AccountInactive": "sw",
                             "TimeSpan": "str", "AccountExpiring": "sw", "PasswordNeverExpires": "sw", "Server": "str"}, module=AD)
def _search_adaccount2(ctx, a):
    _ad(ctx, "Search-ADAccount")
    if a.get("accountinactive"):
        span = _timespan(a["timespan"]) if a.get("timespan") else 90 * 24
        cutoff = ctx.win["clock"] - span * 3600
        out = []
        if not a.get("usersonly"):
            for k, c in ctx.win["computers"].items():
                if c.get("last_logon", ctx.win["clock"]) < cutoff and not c.get("dc"):
                    o = _comp_obj(ctx, k, c, ["LastLogonDate", "Description"])
                    o["_t"] = "ADComputerAccount"
                    o["_cols"] = ["Name", "Enabled", "LastLogonDate", "DistinguishedName"]
                    out.append(o)
        if not a.get("computersonly"):
            for u in ctx.world["ad"]["users"]:
                if u.get("last_logon", ctx.win["clock"]) < cutoff:
                    o = _obj("ADComputerAccount", Name=u["name"], Enabled=u["enabled"], LastLogonDate=PSDateTime(u["last_logon"]), DistinguishedName=_dn(u), _cols=["Name", "Enabled", "LastLogonDate", "DistinguishedName"])
                    out.append(o)
        m.record_evidence(ctx.win, "ad_search", flags="accountinactive" + (",computersonly" if a.get("computersonly") else ""))
        return out
    return _old_search(ctx, a)


VIEWS["ADComputerAccount"] = ("table", ["Name", "Enabled", "LastLogonDate", "DistinguishedName"])


def _comp_target(ctx: Ctx, ident: str, cmd: str):
    n = ident.rstrip("$")
    key = next((k for k in ctx.win["computers"] if k.lower() == n.lower()), None)
    return key


def _disable_ctx(ctx, a):
    ident = a.get("identity") or ""
    key = _comp_target(ctx, ident, "Disable-ADAccount") if ident.endswith("$") or _comp_target(ctx, ident, "x") else None
    if key:
        ctx.win["computers"][key]["enabled"] = False
        ctx.win.setdefault("computer_changes", []).append({"computer": key, "enabled": False, "at": ctx.win["clock"]})
        return []
    return _old_disable(ctx, a)


_old_disable = CMDLETS["disable-adaccount"].fn
CMDLETS["disable-adaccount"].fn = _disable_ctx


def _enable_ctx(ctx, a):
    ident = a.get("identity") or ""
    key = _comp_target(ctx, ident, "Enable-ADAccount") if ident.endswith("$") or _comp_target(ctx, ident, "x") else None
    if key:
        ctx.win["computers"][key]["enabled"] = True
        ctx.win.setdefault("computer_changes", []).append({"computer": key, "enabled": True, "at": ctx.win["clock"]})
        return []
    return _old_enable(ctx, a)


_old_enable = CMDLETS["enable-adaccount"].fn
CMDLETS["enable-adaccount"].fn = _enable_ctx


def _remove_comp_hint(ctx, a):  # Remove-ADComputer
    ident = a["identity"]
    key = _comp_target(ctx, ident, "Remove-ADComputer")
    if not key:
        raise PSError(f"Cannot find an object with identity: '{ident}' under: '{m.BASE_DN}'.", "Remove-ADComputer", "ObjectNotFound", "ActiveDirectoryCmdlet:Microsoft.ActiveDirectory.Management.ADIdentityNotFoundException")
    if ctx.win["computers"][key].get("dc"):
        raise PSError("Remove-ADComputer : Access is denied. A domain controller computer account cannot be deleted.", "Remove-ADComputer", "PermissionDenied")
    if a.get("confirm", True) is not False:
        raise PSError("Remove-ADComputer : confirmation required; re-run with -Confirm:$false.", "Remove-ADComputer", "OperationStopped")
    del ctx.win["computers"][key]
    ctx.win.setdefault("computer_changes", []).append({"computer": key, "deleted": True, "at": ctx.win["clock"]})
    return []


cmdlet("Remove-ADComputer", {"Identity": "str", "Confirm": "bool", "Server": "str"}, ["Identity"], mandatory=["Identity"], mutating=True, module=AD)(_remove_comp_hint)


# nested groups: a group can be a member of another group (`member_of`); membership is transitive for access checks

def _group_names(ctx: Ctx) -> set[str]:
    return {g["name"].lower() for g in ctx.world["ad"]["groups"]}


def _expand_groups(world: dict, direct: set[str]) -> set[str]:
    """Transitive closure of group membership (a group's `member_of` lists its parents)."""
    gs = {g["name"].lower(): g for g in world["ad"].get("groups", [])}
    out = set(direct)
    todo = list(direct)
    while todo:
        cur = todo.pop()
        for p in (gs.get(cur, {}).get("member_of") or []):
            if p.lower() not in out:
                out.add(p.lower())
                todo.append(p.lower())
    return out


_orig_user_groups = m.user_groups


def _user_groups2(world: dict, sam: str) -> set[str]:
    return _expand_groups(world, _orig_user_groups(world, sam))


m.user_groups = _user_groups2

_old_add_member = CMDLETS["add-adgroupmember"].fn
_old_rm_member = CMDLETS["remove-adgroupmember"].fn
_old_get_member = CMDLETS["get-adgroupmember"].fn


def _add_member2(ctx, a):
    _ad(ctx, "Add-ADGroupMember")
    g = _group(ctx, a["identity"], "Add-ADGroupMember")
    rest = []
    for mem in a["members"]:
        mg = next((x for x in ctx.world["ad"]["groups"] if x["name"].lower() == mem.lower()), None)
        if mg is not None and not m.find_user(ctx.world, mem):
            if g["name"].lower() == mg["name"].lower():
                raise PSError("Add-ADGroupMember : A group cannot be a member of itself.", "Add-ADGroupMember", "InvalidOperation")
            if g["name"] not in mg.setdefault("member_of", []):
                mg["member_of"].append(g["name"])
            ctx.win.setdefault("group_nest", []).append({"child": mg["name"], "parent": g["name"], "at": ctx.win["clock"]})
            continue
        rest.append(mem)
    if rest:
        _old_add_member(ctx, dict(a, members=rest))
    return []


CMDLETS["add-adgroupmember"].fn = _add_member2


def _rm_member2(ctx, a):
    g = _group(ctx, a["identity"], "Remove-ADGroupMember")
    rest = []
    for mem in a["members"]:
        mg = next((x for x in ctx.world["ad"]["groups"] if x["name"].lower() == mem.lower()), None)
        if mg is not None and not m.find_user(ctx.world, mem):
            mg["member_of"] = [p for p in mg.get("member_of", []) if p.lower() != g["name"].lower()]
            ctx.win.setdefault("group_unnest", []).append({"child": mg["name"], "parent": g["name"]})
            continue
        rest.append(mem)
    if rest:
        _old_rm_member(ctx, dict(a, members=rest))
    return []


CMDLETS["remove-adgroupmember"].fn = _rm_member2


def _get_member2(ctx, a):
    _ad(ctx, "Get-ADGroupMember")
    g = _group(ctx, a["identity"], "Get-ADGroupMember")
    out = list(_old_get_member(ctx, dict(a, recursive=False)))
    kids = [x for x in ctx.world["ad"]["groups"] if g["name"].lower() in [p.lower() for p in x.get("member_of", [])]]
    for k in kids:
        out.append(_obj("ADPrincipal", distinguishedName=f"CN={k['name']},CN=Users,{m.BASE_DN}", name=k["name"], objectClass="group", objectGUID=_guid("g-" + k["name"]), SamAccountName=k["name"], SID="S-1-5-21-…"))
    if a.get("recursive"):
        flat, seen_g = [], set()
        todo = [x for x in out]
        while todo:
            o = todo.pop(0)
            if o["objectClass"] == "group":
                if o["name"].lower() in seen_g:
                    continue
                seen_g.add(o["name"].lower())
                sub = _get_member2(ctx, {"identity": o["name"], "recursive": False})
                todo += sub
            else:
                flat.append(o)
        out = flat
    m.record_evidence(ctx.win, "group_members", group=g["name"].lower(), recursive=bool(a.get("recursive")))
    return out


CMDLETS["get-adgroupmember"].fn = _get_member2

_old_get_aduser = CMDLETS["get-aduser"].fn


def _get_aduser2(ctx, a):
    props = a.get("properties") or []
    res = _old_get_aduser(ctx, dict(a, properties=[p for p in props if p.lower() not in ("tokengroups", "serviceprincipalnames")]))
    if any(p.lower() in ("tokengroups", "serviceprincipalnames") for p in props):
        for o in res:
            u = m.find_user(ctx.world, o["SamAccountName"])
            if any(p.lower() == "tokengroups" for p in props):
                o["TokenGroups"] = sorted(g for g in _expand_groups(ctx.world, {x.lower() for x in u.get("groups", [])}))
                o["_cols"] = list(o["_cols"]) + ["TokenGroups"]
            if any(p.lower() == "serviceprincipalnames" for p in props):
                o["ServicePrincipalNames"] = list(u.get("spns", []))
                o["_cols"] = list(o["_cols"]) + ["ServicePrincipalNames"]
    return res


CMDLETS["get-aduser"].fn = _get_aduser2

_old_set_pw = CMDLETS["set-adaccountpassword"].fn


def _set_pw2(ctx, a):
    res = _old_set_pw(ctx, a)
    u = m.find_user(ctx.world, a["identity"])
    np = a.get("newpassword")
    if u is not None and isinstance(np, dict):
        u["pw_hash"] = pw_hash(np["value"])
    return res


CMDLETS["set-adaccountpassword"].fn = _set_pw2


# ═════ IIS application pools (IIS: provider) ═════════════════════════════════════

def _pool_path(p: str) -> str | None:
    mm = re.match(r"^IIS:\\AppPools\\([^\\]+)\\?$", p.strip(), re.I)
    return mm.group(1) if mm else None


def pool_start_problem(ctx: Ctx, pool: dict) -> str:
    ident = pool.get("identity")
    if not ident or ident.get("type") != "SpecificUser":
        return ""
    u = m.find_user(ctx.world, ident["user"])
    if u is None:
        return f"The identity {ident['user']} for the application pool '{pool['name']}' does not exist."
    ok, why = m.can_authenticate(ctx.world, u)
    if not ok:
        return f"The identity of application pool '{pool['name']}' is invalid ({why}). The application pool has been disabled."
    if u.get("pw_hash") and ident.get("pw_hash") and u["pw_hash"] != ident["pw_hash"]:
        return f"The identity of application pool '{pool['name']}' is invalid: the password stored for {ident['user']} is not the account's current password."
    return ""


_old_get_ip2 = CMDLETS["get-itemproperty"].fn
_old_set_ip2 = CMDLETS["set-itemproperty"].fn


def _get_ip_iis(ctx, a):
    name = _pool_path(a["path"][0]) if a.get("path") else None
    if name:
        from .windows_ps_roles import _iis
        _iis(ctx, "Get-ItemProperty")
        p = m.iis_pool(ctx.win, name)
        if not p:
            raise PSError(f"Get-ItemProperty : Cannot find path 'IIS:\\AppPools\\{name}' because it does not exist.", "Get-ItemProperty", "ObjectNotFound")
        m.record_evidence(ctx.win, "iis_pool_query", name=name.lower())
        ident = p.get("identity") or {"type": "ApplicationPoolIdentity", "user": ""}
        pm = {"userName": ident.get("user", ""), "identityType": ident["type"], "password": "********" if ident.get("pw_hash") else ""}
        if a.get("name") and any(n.lower() == "processmodel" for n in a["name"]):
            return [dict({"_t": "ProcessModel", "_cols": ["userName", "identityType", "password"]}, **pm)]
        return [dict({"_t": "AppPool", "name": p["name"], "state": p["state"], "processModel": pm, "_cols": ["name", "state"]})]
    return _old_get_ip2(ctx, a)


CMDLETS["get-itemproperty"].fn = _get_ip_iis
VIEWS["ProcessModel"] = ("list", ["userName", "identityType", "password"])
VIEWS["AppPool"] = ("table", ["name", "state"])


def _set_ip_iis(ctx, a):
    name = _pool_path(a.get("path", ""))
    if name:
        from .windows_ps_roles import _iis
        _iis(ctx, "Set-ItemProperty")
        p = m.iis_pool(ctx.win, name)
        if not p:
            raise PSError(f"Set-ItemProperty : Cannot find path 'IIS:\\AppPools\\{name}' because it does not exist.", "Set-ItemProperty", "ObjectNotFound")
        prop = (a.get("name") or "").lower()
        val = a.get("value")
        ident = p.setdefault("identity", {"type": "ApplicationPoolIdentity", "user": ""})
        if prop == "processmodel" and isinstance(val, dict):
            items = {k.lower(): v for k, v in val.items()}
        elif prop.startswith("processmodel."):
            items = {prop.split(".", 1)[1]: val}
        else:
            raise PSError(f"Set-ItemProperty : The property '{a.get('name')}' is not supported for application pools here (processModel, processModel.userName, processModel.password, processModel.identityType).", "Set-ItemProperty", "InvalidArgument")
        if "identitytype" in items:
            t = {"0": "LocalSystem", "1": "LocalService", "2": "NetworkService", "3": "SpecificUser", "4": "ApplicationPoolIdentity"}.get(str(items["identitytype"]), str(items["identitytype"]))
            ident["type"] = t
        if "username" in items:
            ident["user"] = str(items["username"])
            ident["type"] = "SpecificUser"
        if "password" in items:
            ident["pw_hash"] = pw_hash(str(items["password"]))
        ctx.win.setdefault("iis_changes", []).append({"pool": p["name"], "identity": dict(ident)})
        return []
    return _old_set_ip2(ctx, a)


CMDLETS["set-itemproperty"].fn = _set_ip_iis

_old_start_pool = CMDLETS["start-webapppool"].fn


def _start_pool2(ctx, a):
    p = m.iis_pool(ctx.win, a.get("name") or "")
    if p is not None and p.get("identity"):
        prob = pool_start_problem(ctx, p)
        if prob:
            m.add_event(ctx.win, ctx.host, "System", 5021, "Error", "Microsoft-Windows-WAS", prob)
            p["state"] = "Stopped"
            raise PSError(f"Start-WebAppPool : {prob}", "Start-WebAppPool", "InvalidOperation", "System.InvalidOperationException")
    return _old_start_pool(ctx, a)


CMDLETS["start-webapppool"].fn = _start_pool2


# ═════ DHCP options and clients ══════════════════════════════════════════════════

def _opts(sc: dict) -> dict:
    return sc.setdefault("options", {})


def _opt_objs(sc: dict, scope: str) -> list[dict]:
    o = _opts(sc)
    rows = []
    if o.get("router"):
        rows.append(_obj("DhcpServerv4OptionValue", OptionId=3, Name="Router", Type="IPv4Address", Value=list(o["router"]), VendorClass="", UserClass="", PolicyName="", _cols=["OptionId", "Name", "Type", "Value"]))
    if o.get("dns"):
        rows.append(_obj("DhcpServerv4OptionValue", OptionId=6, Name="DNS Servers", Type="IPv4Address", Value=list(o["dns"]), VendorClass="", UserClass="", PolicyName="", _cols=["OptionId", "Name", "Type", "Value"]))
    if o.get("domain"):
        rows.append(_obj("DhcpServerv4OptionValue", OptionId=15, Name="DNS Domain Name", Type="String", Value=[o["domain"]], VendorClass="", UserClass="", PolicyName="", _cols=["OptionId", "Name", "Type", "Value"]))
    return rows


VIEWS["DhcpServerv4OptionValue"] = ("table", ["OptionId", "Name", "Type", "Value"])


@cmdlet("Get-DhcpServerv4OptionValue", {"ScopeId": "str", "ComputerName": "str", "OptionId": "int"}, ["ScopeId"], module=DHCP)
def _get_dhcp_opt(ctx, a):
    d = _dhcp(ctx, a, "Get-DhcpServerv4OptionValue")
    sc = d["scopes"].get(a.get("scopeid", ""))
    if not sc:
        raise PSError("Failed to get option values: specify a valid -ScopeId.", "Get-DhcpServerv4OptionValue", "ObjectNotFound", "DHCP 20010")
    m.record_evidence(ctx.win, "dhcp_options", scope=a["scopeid"])
    rows = _opt_objs(sc, a["scopeid"])
    if a.get("optionid"):
        rows = [r for r in rows if r["OptionId"] == a["optionid"]]
    return rows


@cmdlet("Set-DhcpServerv4OptionValue", {"ScopeId": "str", "ComputerName": "str", "Router": "list", "DnsServer": "list", "DnsDomain": "str", "Force": "sw"}, ["ScopeId"], mandatory=["ScopeId"], mutating=True, module=DHCP)
def _set_dhcp_opt(ctx, a):
    d = _dhcp(ctx, a, "Set-DhcpServerv4OptionValue")
    sc = d["scopes"].get(a["scopeid"])
    if not sc:
        raise PSError(f"Failed to set option values on scope {a['scopeid']}: the scope does not exist.", "Set-DhcpServerv4OptionValue", "ObjectNotFound", "DHCP 20010")
    o = _opts(sc)
    for key, param in (("router", "router"), ("dns", "dnsserver")):
        if a.get(param) is not None:
            for ip in a[param]:
                if not m.valid_ip(ip):
                    raise PSError(f"Set-DhcpServerv4OptionValue : Cannot convert value \"{ip}\" to type \"System.Net.IPAddress\".", "Set-DhcpServerv4OptionValue", "InvalidArgument")
            o[key] = list(a[param])
    if a.get("router") is not None:
        base = a["scopeid"].rsplit(".", 1)[0]
        if any(not x.startswith(base + ".") for x in a["router"]):
            raise PSError("Set-DhcpServerv4OptionValue : The router (option 3) must be an address inside the scope's subnet.", "Set-DhcpServerv4OptionValue", "InvalidArgument", "DHCP 20053")
    if a.get("dnsdomain") is not None:
        o["domain"] = a["dnsdomain"]
    ctx.win.setdefault("dhcp_option_changes", []).append({"scope": a["scopeid"], "options": {k: list(v) if isinstance(v, list) else v for k, v in o.items()}})
    return []


_old_ipconfig = EXTERNALS["ipconfig"]


def _ipconfig2(ctx, args):
    low = [x.lower() for x in args]
    h = m.host_obj(ctx.win, ctx.host)
    dc = h.setdefault("dhcp_client", {}) if h.get("dhcp_enabled") else None
    if "/renew" in low and dc is not None:
        d = ctx.win["dhcp"]
        ip_base = h["ip"].rsplit(".", 1)[0] + ".0"
        sc = d["scopes"].get(ip_base)
        serving, why = m.dhcp_serving(ctx.world) if ctx.host != ctx.world["computer_name"] else (True, "")
        if not sc or sc.get("state") != "Active" or not d.get("authorized") or not serving:
            return "\nWindows IP Configuration\n\nAn error occurred while renewing interface Ethernet0 : unable to contact your DHCP server. Request has timed out."
        o = _opts(sc)
        dc.update(gateway=(o.get("router") or [""])[0], dns=list(o.get("dns", [])), domain=o.get("domain", ""), lease_at=ctx.win["clock"])
        ctx.mutated = True
        ctx.win.setdefault("dhcp_renewals", []).append({"host": ctx.host, "at": ctx.win["clock"]})
        return "\nWindows IP Configuration\n\nEthernet adapter Ethernet0:\n\n   Connection-specific DNS Suffix  . : " + dc["domain"] + "\n   IPv4 Address. . . . . . . . . . . : " + h["ip"] + \
               "\n   Subnet Mask . . . . . . . . . . . : 255.255.255.0\n   Default Gateway . . . . . . . . . : " + (dc["gateway"] or "")
    if "/all" in low and dc is not None:
        dns = dc.get("dns") or []
        m.record_evidence(ctx.win, "ipconfig_all", host=ctx.host)
        return ("\nWindows IP Configuration\n\n   Host Name . . . . . . . . . . . . : " + ctx.host + "\n   Primary Dns Suffix  . . . . . . . : " + m.DOMAIN + "\n\nEthernet adapter Ethernet0:\n\n"
                f"   Connection-specific DNS Suffix  . : {dc.get('domain', '')}\n   DHCP Enabled. . . . . . . . . . . : Yes\n   IPv4 Address. . . . . . . . . . . : {h['ip']}(Preferred)\n"
                f"   Subnet Mask . . . . . . . . . . . : 255.255.255.0\n   Lease Obtained. . . . . . . . . . : {m.human(dc.get('lease_at', ctx.win['clock'] - 3600))}\n"
                f"   Default Gateway . . . . . . . . . : {dc.get('gateway', '')}\n   DHCP Server . . . . . . . . . . . : 10.0.1.12\n   DNS Servers . . . . . . . . . . . : " + ("\n                                       ".join(dns) if dns else ""))
    return _old_ipconfig(ctx, args)


EXTERNALS["ipconfig"] = _ipconfig2
EXTERNALS["ipconfig.exe"] = _ipconfig2


# ═════ File Server Resource Manager ══════════════════════════════════════════════

FSRM = "FileServerResourceManager"


def _fsrm(ctx: Ctx, cmd: str) -> dict:
    h = m.host_obj(ctx.win, ctx.host)
    if FSRM not in h.get("modules", []) or "fsrm" not in h:
        raise PSError(f"The term '{cmd}' is not recognized as the name of a cmdlet, function, script file, or operable program. Check the spelling of the name, or if a path was included, verify that the path is correct and try again.",
                      cmd, "ObjectNotFound", "CommandNotFoundException")
    return h["fsrm"]


def quota_usage(h: dict, path: str) -> int:
    p = path.lower().rstrip("\\") + "\\"
    return sum(v.get("size", 0) for k, v in h["fs"].items() if k.lower().startswith(p) and v.get("type") == "file")


def _quota_obj(h: dict, q: dict) -> dict:
    use = quota_usage(h, q["path"])
    return _obj("FsrmQuota", Path=q["path"], Description=q.get("desc", ""), Disabled=False, Size=PSSize(int(q["size"])), SoftLimit=bool(q.get("soft")), Template=q.get("template", ""), Usage=PSSize(use),
                _cols=["Path", "Description", "Disabled", "Size", "SoftLimit", "Template", "Usage"])


VIEWS["FsrmQuota"] = ("list", ["Path", "Description", "Disabled", "Size", "SoftLimit", "Template", "Usage"])


@cmdlet("Get-FsrmQuota", {"Path": "str"}, ["Path"], module=FSRM)
def _get_quota(ctx, a):
    f = _fsrm(ctx, "Get-FsrmQuota")
    h = m.host_obj(ctx.win, ctx.host)
    m.record_evidence(ctx.win, "fsrm_query", host=ctx.host)
    out = [_quota_obj(h, q) for q in f["quotas"] if not a.get("path") or fnmatch.fnmatch(q["path"].lower(), a["path"].lower())]
    if a.get("path") and not out and "*" not in a["path"]:
        raise PSError(f"Get-FsrmQuota : No quota exists for path '{a['path']}'.", "Get-FsrmQuota", "ObjectNotFound", "HRESULT 0x80045305")
    return out


@cmdlet("Get-FsrmQuotaTemplate", {"Name": "str"}, ["Name"], module=FSRM)
def _get_qtpl(ctx, a):
    f = _fsrm(ctx, "Get-FsrmQuotaTemplate")
    m.record_evidence(ctx.win, "fsrm_query", host=ctx.host)
    return [_obj("FsrmQuotaTemplate", Name=n, Description="", Size=PSSize(int(t["size"])), SoftLimit=bool(t.get("soft")), _cols=["Name", "Description", "Size", "SoftLimit"]) for n, t in f["templates"].items()
            if not a.get("name") or n.lower() == a["name"].lower()]


VIEWS["FsrmQuotaTemplate"] = ("table", ["Name", "Description", "Size", "SoftLimit"])


@cmdlet("Set-FsrmQuota", {"Path": "str", "Size": "str", "SoftLimit": "bool", "Description": "str", "Template": "str"}, ["Path"], mandatory=["Path"], mutating=True, module=FSRM)
def _set_quota(ctx, a):
    f = _fsrm(ctx, "Set-FsrmQuota")
    q = next((x for x in f["quotas"] if x["path"].lower() == a["path"].lower().rstrip("\\")), None)
    if q is None:
        raise PSError(f"Set-FsrmQuota : No quota exists for path '{a['path']}'.", "Set-FsrmQuota", "ObjectNotFound", "HRESULT 0x80045305")
    if a.get("size") is not None:
        from .windows_ps_host import _size
        q["size"] = _size(a["size"])
        q["template"] = ""   # a size override detaches the quota from its template
    if "softlimit" in a:
        q["soft"] = a["softlimit"]
    if a.get("template"):
        t = f["templates"].get(a["template"])
        if t is None:
            raise PSError(f"Set-FsrmQuota : The quota template '{a['template']}' does not exist.", "Set-FsrmQuota", "ObjectNotFound")
        q["size"], q["soft"], q["template"] = t["size"], t.get("soft", False), a["template"]
    ctx.win.setdefault("fsrm_changes", []).append({"path": q["path"].lower(), "size": q["size"], "soft": q.get("soft", False)})
    return []


@cmdlet("Set-FsrmQuotaTemplate", {"Name": "str", "Size": "str", "SoftLimit": "bool"}, ["Name"], mandatory=["Name"], mutating=True, module=FSRM)
def _set_qtpl(ctx, a):
    f = _fsrm(ctx, "Set-FsrmQuotaTemplate")
    t = f["templates"].get(a["name"])
    if t is None:
        raise PSError(f"Set-FsrmQuotaTemplate : The quota template '{a['name']}' does not exist.", "Set-FsrmQuotaTemplate", "ObjectNotFound")
    from .windows_ps_host import _size
    if a.get("size") is not None:
        t["size"] = _size(a["size"])
        for q in f["quotas"]:
            if q.get("template") == a["name"]:
                q["size"] = t["size"]
    if "softlimit" in a:
        t["soft"] = a["softlimit"]
    ctx.win.setdefault("fsrm_template_changes", []).append({"template": a["name"], "size": t["size"]})
    return []


# ═════ WSUS client reporting ═════════════════════════════════════════════════════

WU_POLICY = "HKLM:\\SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate"


def wsus_url(win: dict, host: str) -> str:
    return to_str(ws.reg_get(win, host, WU_POLICY, "WUServer") or "")


def _scan(ctx: Ctx, why: str) -> str:
    win = ctx.win
    host = ctx.host
    use = ws.reg_get(win, host, WU_POLICY + "\\AU", "UseWUServer")
    url = wsus_url(win, host)
    wsus = win.setdefault("wsus", {"url": "http://wsus01.corp.fixitlab.local:8530", "reported": {}})
    m.record_evidence(win, "wsus_scan", host=host, url=url.lower(), ok=bool(use) and url.lower() == wsus["url"].lower())
    if int(use or 0) == 1 and url:
        if url.lower() != wsus["url"].lower():
            m.add_event(win, host, "System", 25, "Warning", "Microsoft-Windows-WindowsUpdateClient", f"Windows Update failed to detect updates: error 0x80244022 contacting {url}.")
            return f"The scan could not reach the update server {url} (error 0x80244022)."
        wsus["reported"][host] = win["clock"]
        return "Scan started; the computer reported its status to the WSUS server."
    return "Windows Update is not configured to use a WSUS server on this computer; it scanned Microsoft Update directly."


@external("wuauclt", "wuauclt.exe")
def _wuauclt(ctx, args):
    low = [x.lower() for x in args]
    if not any(x in low for x in ("/detectnow", "/reportnow", "/resetauthorization")):
        return "wuauclt: /detectnow, /reportnow and /resetauthorization are available in this lab console."
    ctx.mutated = True
    _scan(ctx, "wuauclt")
    return ""


@external("usoclient", "usoclient.exe")
def _usoclient(ctx, args):
    low = [x.lower() for x in args]
    if not low or low[0] not in ("startscan", "startdownload", "startinstall"):
        return "UsoClient: StartScan is available in this lab console."
    ctx.mutated = True
    _scan(ctx, "usoclient")
    return ""


@cmdlet("Get-WsusComputer", {"NameIncludes": "str", "All": "sw"}, ["NameIncludes"])
def _get_wsus_computer(ctx, a):
    h = m.host_obj(ctx.win, ctx.host)
    if "UpdateServices" not in h.get("modules", []):
        raise PSError("The term 'Get-WsusComputer' is not recognized as the name of a cmdlet, function, script file, or operable program. Check the spelling of the name, or if a path was included, verify that the path is correct and try again.",
                      "Get-WsusComputer", "ObjectNotFound", "CommandNotFoundException")
    wsus = ctx.win.setdefault("wsus", {"url": "http://wsus01.corp.fixitlab.local:8530", "reported": {}})
    m.record_evidence(ctx.win, "wsus_query", host=ctx.host)
    out = []
    for name in wsus.get("known", []):
        if a.get("nameincludes") and a["nameincludes"].lower() not in name.lower():
            continue
        ts = wsus["reported"].get(name)
        out.append(_obj("WsusComputer", FullDomainName=f"{name.lower()}.{m.DOMAIN}", IPAddress=(m.host_obj(ctx.win, name) or {}).get("ip", ""), LastSyncTime=PSDateTime(ts) if ts else "never",
                        LastReportedStatusTime=PSDateTime(ts) if ts else "never", _cols=["FullDomainName", "IPAddress", "LastSyncTime", "LastReportedStatusTime"]))
    return out


VIEWS["WsusComputer"] = ("table", ["FullDomainName", "IPAddress", "LastSyncTime", "LastReportedStatusTime"])


@cmdlet("Get-IISAppPool", {"Name": "str"}, ["Name"])
def _get_iisapppool(ctx, a):
    from .windows_ps_roles import _iis
    iis = _iis(ctx, "Get-IISAppPool")
    m.record_evidence(ctx.win, "iis_pool_query", name=(a.get("name") or "*").lower())
    out = []
    for p in iis["pools"]:
        if a.get("name") and p["name"].lower() != a["name"].lower():
            continue
        ident = p.get("identity") or {"type": "ApplicationPoolIdentity", "user": ""}
        out.append(_obj("IISAppPool", Name=p["name"], Status=p["state"], ManagedRuntimeVersion="v4.0", Identity=ident.get("user") or ident["type"], IdentityType=ident["type"],
                        _cols=["Name", "Status", "ManagedRuntimeVersion", "Identity"]))
    if a.get("name") and not out:
        raise PSError(f"Get-IISAppPool : Cannot find the application pool '{a['name']}'.", "Get-IISAppPool", "ObjectNotFound")
    return out


VIEWS["IISAppPool"] = ("table", ["Name", "Status", "ManagedRuntimeVersion", "Identity"])
