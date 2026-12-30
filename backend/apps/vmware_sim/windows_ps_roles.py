"""Directory, name-resolution, policy, sharing, firewall, web and update cmdlets for the graded Windows labs.

Parameter and property names follow Microsoft Learn (ActiveDirectory, DnsServer, DhcpServer, GroupPolicy, SmbShare,
NetSecurity, WebAdministration, ScheduledTasks, PSWindowsUpdate). A cmdlet is only available on a host that has its
module (a plain client has no RSAT), exactly as on a real machine.
"""

from __future__ import annotations

import fnmatch
import re
import uuid
import zlib

from . import windows_model as m
from .windows_ps import PSDate, PSError, VIEWS, Ctx, _prop, cmdlet, text
from .windows_ps_cmds import _host, _need_module, _obj, _items, start_service, PSSize

TRUE_WORDS = ("$true", "true", "1", "yes")


def _guid(seed: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, seed))


def _timespan(raw) -> float:
    """-> hours. Accepts d.hh:mm:ss, hh:mm:ss, plain number of days (PowerShell's int -> days is not applied; hours not assumed)."""
    s = str(raw).strip()
    mm = re.fullmatch(r"(?:(\d+)\.)?(\d+):(\d+):(\d+)", s)
    if mm:
        d, h, mi, se = (int(x or 0) for x in mm.groups())
        return d * 24 + h + mi / 60 + se / 3600
    mm = re.fullmatch(r"(\d+)\.(\d+):(\d+)", s)
    if mm:
        return int(mm.group(1)) * 24 + int(mm.group(2)) + int(mm.group(3)) / 60
    raise PSError(f"Cannot convert value \"{raw}\" to type \"System.TimeSpan\". Error: \"String was not recognized as a valid TimeSpan.\"",
                  "", "InvalidArgument", "ParameterBindingArgumentTransformationException")


def _ts_fmt(hours: float) -> str:
    total = int(round(hours * 3600))
    d, rem = divmod(total, 86400)
    h, rem = divmod(rem, 3600)
    mi, se = divmod(rem, 60)
    return f"{d}.{h:02d}:{mi:02d}:{se:02d}" if d else f"{h:02d}:{mi:02d}:{se:02d}"


def _date_arg(ctx: Ctx, raw) -> float:
    if isinstance(raw, (int, float)):
        return float(raw)
    s = str(raw).strip()
    for pat, order in ((r"(\d{4})-(\d{1,2})-(\d{1,2})", "ymd"), (r"(\d{1,2})/(\d{1,2})/(\d{4})", "mdy")):
        mm = re.fullmatch(pat, s)
        if mm:
            a, b, c = (int(x) for x in mm.groups())
            y, mo, d = (a, b, c) if order == "ymd" else (c, a, b)
            import calendar
            return float(calendar.timegm((y, mo, d, 0, 0, 0)))
    raise PSError(f"Cannot convert value \"{raw}\" to type \"System.DateTime\". Error: \"String was not recognized as a valid DateTime.\"",
                  "", "InvalidArgument", "ParameterBindingArgumentTransformationException")


def _bool(v) -> bool:
    return v if isinstance(v, bool) else str(v).lower() in TRUE_WORDS


# ═══════════════════════════ Active Directory ═══════════════════════════════════

AD = "ActiveDirectory"
CORE_USER_COLS = ["DistinguishedName", "Enabled", "GivenName", "Name", "ObjectClass", "ObjectGUID", "SamAccountName", "SID", "Surname", "UserPrincipalName"]


def _dn(u: dict) -> str:
    return f"CN={u.get('display') or u['name']},{'OU=' + u['ou'] + ',' if u.get('ou') not in (None, 'Users') else 'CN=Users,'}{m.BASE_DN}"


def _aduser(ctx: Ctx, u: dict, props: list[str] | None = None) -> dict:
    w = ctx.world
    name = u.get("display") or u["name"]
    parts = name.split(" ")
    ext = {
        "LockedOut": bool(u.get("locked")), "BadLogonCount": u.get("bad_logon_count", 0),
        "LastBadPasswordAttempt": PSDate(u["lockout_time"]) if u.get("lockout_time") else "",
        "PasswordLastSet": PSDate(float(u["pwd_last_set"])) if u.get("pwd_last_set") and not u.get("must_change_pw") else "",
        "PasswordExpired": m.password_expired(w, u), "PasswordNeverExpires": bool(u.get("password_never_expires")),
        "AccountExpirationDate": PSDate(u["account_expires"]) if u.get("account_expires") else "",
        "LockoutTime": PSDate(u["lockout_time"]) if u.get("lockout_time") else 0,
        "MemberOf": [f"CN={g},CN=Users,{m.BASE_DN}" for g in u.get("groups", []) if g != "Domain Users"],
        "Description": u.get("description", ""), "LastLogonDate": PSDate(ctx.win["clock"] - 3600 * 5),
        "CannotChangePassword": False, "AccountLockoutTime": PSDate(u["lockout_time"]) if u.get("lockout_time") else "",
        "msDS-User-Account-Control-Computed": 0,
    }
    o = _obj("ADUser", DistinguishedName=_dn(u), Enabled=bool(u.get("enabled")), GivenName=parts[0], Name=name, ObjectClass="user",
             ObjectGUID=_guid("u-" + u["name"]), SamAccountName=u["name"], SID="S-1-5-21-1004336348-1177238915-682003330-" + str(1100 + zlib.crc32(u["name"].encode()) % 800),
             Surname=" ".join(parts[1:]), UserPrincipalName=u.get("upn", f"{u['name']}@{m.DOMAIN}"))
    cols = list(CORE_USER_COLS)
    for p in props or []:
        if p == "*":
            for k, v in ext.items():
                o[k] = v
                if k not in cols:
                    cols.append(k)
            continue
        key = next((k for k in ext if k.lower() == p.lower()), None)
        if key:
            o[key] = ext[key]
            if key not in cols:
                cols.append(key)
        elif p.lower() not in [c.lower() for c in cols]:
            raise PSError(f"One or more properties are invalid.\nParameter name: {p}", "Get-ADUser", "InvalidArgument", "ActiveDirectoryCmdlet:System.ArgumentException")
    o["_cols"] = cols
    return o


VIEWS["ADUser"] = ("list", CORE_USER_COLS)


def _need_user(ctx: Ctx, ident: str, cmd: str) -> dict:
    u = m.find_user(ctx.world, ident)
    if not u:
        raise PSError(f"Cannot find an object with identity: '{ident}' under: '{m.BASE_DN}'.", cmd, "ObjectNotFound",
                      f"ActiveDirectoryCmdlet:Microsoft.ActiveDirectory.Management.ADIdentityNotFoundException,Microsoft.ActiveDirectory.Management.Commands.{cmd.replace('-', '')}")
    return u


def _ad(ctx: Ctx, cmd: str) -> None:
    _need_module(ctx, AD, cmd)


def _filter_expr(expr: str) -> str:
    return re.sub(r"(?<![\w$.])([A-Za-z]\w*)(\s+-(?:eq|ne|like|match|gt|lt|ge|le|notlike)\b)", r"$_.\1\2", expr)


@cmdlet("Get-ADUser", {"Identity": "str", "Filter": "any", "Properties": "list", "Server": "str", "SearchBase": "str"}, ["Identity"], module=AD)
def _get_aduser(ctx, a):
    _ad(ctx, "Get-ADUser")
    from .windows_ps import eval_condition
    props = a.get("properties")
    if a.get("identity"):
        u = _need_user(ctx, a["identity"], "Get-ADUser")
        m.record_evidence(ctx.win, "ad_user", user=u["name"].lower(), props=",".join(props or []).lower())
        return [_aduser(ctx, u, props)]
    flt = a.get("filter")
    if flt is None:
        raise PSError("Get-ADUser : Either -Identity or -Filter is required.", "Get-ADUser", "InvalidArgument")
    expr = flt[1] if isinstance(flt, tuple) else str(flt)
    users = [_aduser(ctx, u, (props or []) + ["LockedOut", "PasswordExpired", "AccountExpirationDate"]) for u in ctx.world["ad"]["users"]]
    if expr.strip() != "*":
        known = {k.lower() for k in users[0]} if users else set()
        for name in re.findall(r"(?<![\w$.'\"])([A-Za-z]\w*)\s+-(?:eq|ne|like|match|gt|lt|ge|le|notlike)\b", expr):
            if name.lower() not in known:
                raise PSError(f"Error parsing query: '{expr.strip()}' Error Message: 'syntax error' at position: {expr.find(name)}.", "Get-ADUser", "ParserError",
                              "ActiveDirectoryCmdlet:Microsoft.ActiveDirectory.Management.ADException")
        users = [o for o in users if eval_condition(ctx, _filter_expr(expr), o)]
    out = []
    for o in users:
        o = dict(o)
        o["_cols"] = list(CORE_USER_COLS) + [p for p in (props or []) if p != "*"] if props else list(CORE_USER_COLS)
        out.append(o)
    m.record_evidence(ctx.win, "ad_user_filter", filter=expr.strip().lower(), props=",".join(props or []).lower())
    return out


@cmdlet("Search-ADAccount", {"LockedOut": "sw", "AccountDisabled": "sw", "AccountExpired": "sw", "PasswordExpired": "sw", "UsersOnly": "sw",
                             "AccountExpiring": "sw", "PasswordNeverExpires": "sw", "Server": "str"}, module=AD)
def _search_adaccount(ctx, a):
    _ad(ctx, "Search-ADAccount")
    flags = [k for k in ("lockedout", "accountdisabled", "accountexpired", "passwordexpired", "passwordneverexpires") if a.get(k)]
    if not flags:
        raise PSError("Parameter set cannot be resolved using the specified named parameters.", "Search-ADAccount", "InvalidArgument", "AmbiguousParameterSet")
    out = []
    for u in ctx.world["ad"]["users"]:
        hit = ((a.get("lockedout") and u.get("locked")) or (a.get("accountdisabled") and not u.get("enabled"))
               or (a.get("accountexpired") and m.account_expired(ctx.world, u)) or (a.get("passwordexpired") and m.password_expired(ctx.world, u))
               or (a.get("passwordneverexpires") and u.get("password_never_expires")))
        if hit:
            o = _aduser(ctx, u, ["LockedOut", "PasswordExpired", "AccountExpirationDate", "PasswordNeverExpires", "LastLogonDate"])
            o["_t"] = "ADAccount"
            o["_cols"] = ["Name", "SamAccountName", "Enabled", "LockedOut", "PasswordExpired"]
            out.append(o)
    m.record_evidence(ctx.win, "ad_search", flags=",".join(flags))
    return out


VIEWS["ADAccount"] = ("table", ["Name", "SamAccountName", "Enabled", "LockedOut", "PasswordExpired", "DistinguishedName"])


@cmdlet("Unlock-ADAccount", {"Identity": "str", "Server": "str", "PassThru": "sw"}, ["Identity"], pipeline="Identity", mutating=True, module=AD)
def _unlock(ctx, a):
    _ad(ctx, "Unlock-ADAccount")
    u = _need_user(ctx, a.get("identity") or (_prop((_items(a) or [{}])[0], "SamAccountName") or ""), "Unlock-ADAccount")
    m.unlock_user(ctx.world, u["name"])
    return [_aduser(ctx, u)] if a.get("passthru") else []


@cmdlet("Enable-ADAccount", {"Identity": "str", "Server": "str", "PassThru": "sw"}, ["Identity"], mandatory=["Identity"], mutating=True, module=AD)
def _enable(ctx, a):
    _ad(ctx, "Enable-ADAccount")
    _need_user(ctx, a["identity"], "Enable-ADAccount")["enabled"] = True
    return []


@cmdlet("Disable-ADAccount", {"Identity": "str", "Server": "str", "PassThru": "sw"}, ["Identity"], mandatory=["Identity"], mutating=True, module=AD)
def _disable(ctx, a):
    _ad(ctx, "Disable-ADAccount")
    _need_user(ctx, a["identity"], "Disable-ADAccount")["enabled"] = False
    return []


@cmdlet("Set-ADAccountPassword", {"Identity": "str", "Reset": "sw", "NewPassword": "any", "OldPassword": "any", "Server": "str", "PassThru": "sw"},
        ["Identity"], mandatory=["Identity"], mutating=True, module=AD)
def _set_pw(ctx, a):
    _ad(ctx, "Set-ADAccountPassword")
    u = _need_user(ctx, a["identity"], "Set-ADAccountPassword")
    if not a.get("reset"):
        raise PSError("Set-ADAccountPassword : Specify -Reset with -NewPassword (changing a password with -OldPassword is not modelled).",
                      "Set-ADAccountPassword", "InvalidArgument")
    np = a.get("newpassword")
    if not (isinstance(np, dict) and np.get("_t") == "SecureString"):
        raise PSError("Cannot process argument transformation on parameter 'NewPassword'. Cannot convert the value to type System.Security.SecureString "
                      "(use (ConvertTo-SecureString '<value>' -AsPlainText -Force)).", "Set-ADAccountPassword", "InvalidData")
    bad = m.check_password(ctx.world, u["name"], np["value"])
    if bad:
        raise PSError(bad, "Set-ADAccountPassword", "InvalidData", "ActiveDirectoryServer:1325,Microsoft.ActiveDirectory.Management.Commands.SetADAccountPassword")
    u["pwd_last_set"] = ctx.win["clock"]
    u["must_change_pw"] = False
    for s in [s for h in ctx.win["hosts"] for s in m.host_services(ctx.world, h)]:
        pass
    return []


@cmdlet("Set-ADUser", {"Identity": "str", "ChangePasswordAtLogon": "bool", "PasswordNeverExpires": "bool", "Enabled": "bool", "AccountExpirationDate": "any",
                       "Description": "str", "Server": "str", "PassThru": "sw"}, ["Identity"], mandatory=["Identity"], mutating=True, module=AD)
def _set_aduser(ctx, a):
    _ad(ctx, "Set-ADUser")
    u = _need_user(ctx, a["identity"], "Set-ADUser")
    if "changepasswordatlogon" in a:
        u["must_change_pw"] = a["changepasswordatlogon"]
    if "passwordneverexpires" in a:
        u["password_never_expires"] = a["passwordneverexpires"]
        if a["passwordneverexpires"]:
            ctx.win.setdefault("pw_never_expires_set", []).append(u["name"])
    if "enabled" in a:
        u["enabled"] = a["enabled"]
    if "accountexpirationdate" in a:
        v = a["accountexpirationdate"]
        u["account_expires"] = 0 if v in (None, "", "$null") else _date_arg(ctx, v)
    if "description" in a:
        u["description"] = a["description"]
    return []


@cmdlet("Set-ADAccountExpiration", {"Identity": "str", "DateTime": "any", "TimeSpan": "str", "Server": "str"}, ["Identity", "DateTime"],
        mandatory=["Identity"], mutating=True, module=AD)
def _set_acct_exp(ctx, a):
    _ad(ctx, "Set-ADAccountExpiration")
    u = _need_user(ctx, a["identity"], "Set-ADAccountExpiration")
    if "datetime" not in a:
        raise PSError("Set-ADAccountExpiration : Specify -DateTime (this lab console does not model -TimeSpan).", "Set-ADAccountExpiration", "InvalidArgument")
    u["account_expires"] = _date_arg(ctx, a["datetime"])
    return []


@cmdlet("Clear-ADAccountExpiration", {"Identity": "str", "Server": "str"}, ["Identity"], mandatory=["Identity"], mutating=True, module=AD)
def _clear_acct_exp(ctx, a):
    _ad(ctx, "Clear-ADAccountExpiration")
    u = _need_user(ctx, a["identity"], "Clear-ADAccountExpiration")
    u["account_expires"] = 0
    ctx.win.setdefault("expiry_cleared", []).append(u["name"])
    return []


@cmdlet("Get-ADDefaultDomainPasswordPolicy", {"Identity": "str", "Server": "str"}, module=AD)
def _get_pwpolicy(ctx, a):
    _ad(ctx, "Get-ADDefaultDomainPasswordPolicy")
    p = ctx.win["policy"]
    m.record_evidence(ctx.win, "pw_policy")
    return [_obj("ADDefaultDomainPasswordPolicy", ComplexityEnabled=p["complexity"], DistinguishedName=m.BASE_DN, LockoutDuration=_ts_fmt(p["lockout_duration_min"] / 60),
                 LockoutObservationWindow=_ts_fmt(p["observation_min"] / 60), LockoutThreshold=p["lockout_threshold"], MaxPasswordAge=_ts_fmt(p["max_age_days"] * 24),
                 MinPasswordAge="1.00:00:00", MinPasswordLength=p["min_len"], PasswordHistoryCount=p["history"], ReversibleEncryptionEnabled=False)]


VIEWS["ADDefaultDomainPasswordPolicy"] = ("list", ["ComplexityEnabled", "DistinguishedName", "LockoutDuration", "LockoutObservationWindow", "LockoutThreshold",
                                                   "MaxPasswordAge", "MinPasswordAge", "MinPasswordLength", "PasswordHistoryCount", "ReversibleEncryptionEnabled"])


@cmdlet("Set-ADDefaultDomainPasswordPolicy", {"Identity": "str", "LockoutThreshold": "int", "LockoutDuration": "str", "LockoutObservationWindow": "str",
                                              "MaxPasswordAge": "str", "MinPasswordLength": "int", "ComplexityEnabled": "bool", "PasswordHistoryCount": "int",
                                              "Server": "str"}, ["Identity"], mandatory=["Identity"], mutating=True, module=AD)
def _set_pwpolicy(ctx, a):
    _ad(ctx, "Set-ADDefaultDomainPasswordPolicy")
    p = ctx.win["policy"]
    if "lockoutthreshold" in a:
        p["lockout_threshold"] = a["lockoutthreshold"]
    if "lockoutduration" in a:
        p["lockout_duration_min"] = _timespan(a["lockoutduration"]) * 60
    if "lockoutobservationwindow" in a:
        p["observation_min"] = _timespan(a["lockoutobservationwindow"]) * 60
    if "maxpasswordage" in a:
        p["max_age_days"] = _timespan(a["maxpasswordage"]) / 24
    if "minpasswordlength" in a:
        p["min_len"] = a["minpasswordlength"]
    if "complexityenabled" in a:
        p["complexity"] = a["complexityenabled"]
    if "passwordhistorycount" in a:
        p["history"] = a["passwordhistorycount"]
    ctx.win.setdefault("policy_changes", []).append(dict(p))
    return []


def _group(ctx: Ctx, name: str, cmd: str) -> dict:
    g = next((x for x in ctx.world["ad"]["groups"] if x["name"].lower() == (name or "").lower()), None)
    if not g:
        raise PSError(f"Cannot find an object with identity: '{name}' under: '{m.BASE_DN}'.", cmd, "ObjectNotFound",
                      "ActiveDirectoryCmdlet:Microsoft.ActiveDirectory.Management.ADIdentityNotFoundException")
    return g


@cmdlet("Get-ADGroupMember", {"Identity": "str", "Recursive": "sw", "Server": "str"}, ["Identity"], mandatory=["Identity"], module=AD)
def _get_adgroupmember(ctx, a):
    _ad(ctx, "Get-ADGroupMember")
    g = _group(ctx, a["identity"], "Get-ADGroupMember")
    out = []
    for u in ctx.world["ad"]["users"]:
        if g["name"].lower() in [x.lower() for x in u.get("groups", [])]:
            out.append(_obj("ADPrincipal", distinguishedName=_dn(u), name=u.get("display") or u["name"], objectClass="user", objectGUID=_guid("u-" + u["name"]),
                            SamAccountName=u["name"], SID="S-1-5-21-…"))
    for cn, c in ctx.win["computers"].items():
        if g["name"].lower() in [x.lower() for x in c.get("groups", [])]:
            out.append(_obj("ADPrincipal", distinguishedName=c["dn"], name=cn, objectClass="computer", objectGUID=_guid("c-" + cn), SamAccountName=cn + "$", SID="S-1-5-21-…"))
    m.record_evidence(ctx.win, "group_members", group=g["name"].lower())
    return out


VIEWS["ADPrincipal"] = ("list", ["distinguishedName", "name", "objectClass", "objectGUID", "SamAccountName", "SID"])


@cmdlet("Get-ADPrincipalGroupMembership", {"Identity": "str", "Server": "str"}, ["Identity"], mandatory=["Identity"], module=AD)
def _get_pgm(ctx, a):
    _ad(ctx, "Get-ADPrincipalGroupMembership")
    ident = a["identity"]
    c = ctx.win["computers"].get(ident.rstrip("$"))
    if c:
        names = c.get("groups", []) + ["Domain Computers"]
    else:
        names = _need_user(ctx, ident, "Get-ADPrincipalGroupMembership").get("groups", [])
    m.record_evidence(ctx.win, "principal_groups", who=ident.lower())
    return [_obj("ADGroup", DistinguishedName=f"CN={g},CN=Users,{m.BASE_DN}", GroupCategory="Security", GroupScope="Global", Name=g, ObjectClass="group",
                 ObjectGUID=_guid("g-" + g), SamAccountName=g, SID="S-1-5-21-…") for g in names]


VIEWS["ADGroup"] = ("list", ["DistinguishedName", "GroupCategory", "GroupScope", "Name", "ObjectClass", "ObjectGUID", "SamAccountName", "SID"])


@cmdlet("Add-ADGroupMember", {"Identity": "str", "Members": "list", "Server": "str", "PassThru": "sw"}, ["Identity", "Members"], mandatory=["Identity", "Members"],
        mutating=True, module=AD)
def _add_member(ctx, a):
    _ad(ctx, "Add-ADGroupMember")
    g = _group(ctx, a["identity"], "Add-ADGroupMember")
    for mem in a["members"]:
        comp = ctx.win["computers"].get(mem.rstrip("$")) if mem.endswith("$") or mem in ctx.win["computers"] else None
        if comp is not None:
            if g["name"] not in comp["groups"]:
                comp["groups"].append(g["name"])
            continue
        u = _need_user(ctx, mem, "Add-ADGroupMember")
        if g["name"] not in u["groups"]:
            u["groups"].append(g["name"])
        ctx.win.setdefault("group_adds", []).append({"user": u["name"], "group": g["name"]})
    return []


@cmdlet("Remove-ADGroupMember", {"Identity": "str", "Members": "list", "Confirm": "bool", "Server": "str"}, ["Identity", "Members"],
        mandatory=["Identity", "Members"], mutating=True, module=AD)
def _remove_member(ctx, a):
    _ad(ctx, "Remove-ADGroupMember")
    g = _group(ctx, a["identity"], "Remove-ADGroupMember")
    for mem in a["members"]:
        comp = ctx.win["computers"].get(mem.rstrip("$")) if mem.endswith("$") or mem in ctx.win["computers"] else None
        if comp is not None:
            comp["groups"] = [x for x in comp["groups"] if x.lower() != g["name"].lower()]
            continue
        u = _need_user(ctx, mem, "Remove-ADGroupMember")
        u["groups"] = [x for x in u["groups"] if x.lower() != g["name"].lower()]
        ctx.win.setdefault("group_removes", []).append({"user": u["name"], "group": g["name"]})
    return []


@cmdlet("Get-ADComputer", {"Identity": "str", "Properties": "list", "Filter": "any", "Server": "str"}, ["Identity"], module=AD)
def _get_adcomputer(ctx, a):
    _ad(ctx, "Get-ADComputer")
    comps = ctx.win["computers"]
    if not a.get("identity"):
        raise PSError("Get-ADComputer : Either -Identity or -Filter is required.", "Get-ADComputer", "InvalidArgument")
    n = a["identity"].rstrip("$")
    key = next((k for k in comps if k.lower() == n.lower()), None)
    if not key:
        raise PSError(f"Cannot find an object with identity: '{a['identity']}' under: '{m.BASE_DN}'.", "Get-ADComputer", "ObjectNotFound",
                      "ActiveDirectoryCmdlet:Microsoft.ActiveDirectory.Management.ADIdentityNotFoundException")
    c = comps[key]
    o = _obj("ADComputer", DNSHostName=f"{key}.{m.DOMAIN}", DistinguishedName=c["dn"], Enabled=True, Name=key, ObjectClass="computer",
             ObjectGUID=_guid("c-" + key), SamAccountName=key + "$", SID="S-1-5-21-…", UserPrincipalName="")
    cols = ["DistinguishedName", "DNSHostName", "Enabled", "Name", "ObjectClass", "ObjectGUID", "SamAccountName", "SID", "UserPrincipalName"]
    for p in a.get("properties") or []:
        if p.lower() == "memberof":
            o["MemberOf"] = [f"CN={g},CN=Users,{m.BASE_DN}" for g in c.get("groups", [])]
            cols.append("MemberOf")
    o["_cols"] = cols
    m.record_evidence(ctx.win, "ad_computer", name=key.lower())
    return [o]


VIEWS["ADComputer"] = ("list", ["DistinguishedName", "DNSHostName", "Enabled", "Name", "ObjectClass", "ObjectGUID", "SamAccountName", "SID", "UserPrincipalName"])


def _ous(win: dict) -> list[str]:
    return win.setdefault("ous", [f"OU=Workstations,{m.BASE_DN}", f"OU=Engineering,OU=Workstations,{m.BASE_DN}", f"OU=Sales,OU=Workstations,{m.BASE_DN}",
                                  f"OU=Servers,{m.BASE_DN}", f"CN=Computers,{m.BASE_DN}", f"OU=Domain Controllers,{m.BASE_DN}"])


@cmdlet("Move-ADObject", {"Identity": "str", "TargetPath": "str", "Server": "str"}, ["Identity", "TargetPath"], mandatory=["Identity", "TargetPath"],
        mutating=True, module=AD)
def _move_adobject(ctx, a):
    _ad(ctx, "Move-ADObject")
    comp = next((k for k, c in ctx.win["computers"].items() if c["dn"].lower() == a["identity"].lower()), None)
    if not comp:
        raise PSError(f"Cannot find an object with identity: '{a['identity']}' under: '{m.BASE_DN}'.", "Move-ADObject", "ObjectNotFound",
                      "ActiveDirectoryCmdlet:Microsoft.ActiveDirectory.Management.ADIdentityNotFoundException")
    if a["targetpath"].lower() not in [x.lower() for x in _ous(ctx.win)]:
        raise PSError("Directory object not found", "Move-ADObject", "ObjectNotFound", "ActiveDirectoryServer:8240,Microsoft.ActiveDirectory.Management.Commands.MoveADObject")
    ctx.win["computers"][comp]["dn"] = f"CN={comp},{a['targetpath']}"
    ctx.win.setdefault("moves", []).append({"computer": comp, "to": a["targetpath"], "at": ctx.win["clock"]})
    return []


# ═══════════════════════════ DNS Server ═════════════════════════════════════════

DNSM = "DnsServer"


def _dns_host(ctx: Ctx, a: dict, cmd: str) -> str:
    host = _host(ctx, a.get("computername"))
    h = m.host_obj(ctx.win, host)
    if DNSM not in h.get("modules", []):
        raise PSError(f"The term '{cmd}' is not recognized as the name of a cmdlet, function, script file, or operable program. Check the spelling of the name, or "
                      "if a path was included, verify that the path is correct and try again.", cmd, "ObjectNotFound", "CommandNotFoundException")
    return host


def _zone(ctx: Ctx, host: str, name: str, cmd: str) -> dict:
    win = ctx.win
    z = win["dns"].get("secondary", {}).get(name.lower()) if host == "DC02" else m.zone(win, name)
    if z is None:
        raise PSError(f"Failed to get zone information for the zone '{name}' on server '{host}'. The zone was not found on the DNS server.", cmd, "ObjectNotFound",
                      "WIN32 9601,Get-DnsServerZone")
    return z


def _zone_obj(name: str, z: dict) -> dict:
    return _obj("DnsServerZone", ZoneName=name, ZoneType=z["type"], IsAutoCreated=False, IsDsIntegrated=z.get("ds", False), IsReverseLookupZone=False, IsSigned=False,
                DynamicUpdate=z.get("dynamic", "None"), SecureSecondaries=z.get("secure_secondaries", "NoTransfer"), SecondaryServers=z.get("secondary_servers", []),
                Notify=z.get("notify", "NoNotify"), NotifyServers=z.get("notify_servers", []), MasterServers=z.get("masters", []), IsPaused=False,
                IsShutdown=z.get("status") == "expired", ZoneFile=f"{name}.dns" if not z.get("ds") else "",
                _cols=["ZoneName", "ZoneType", "IsAutoCreated", "IsDsIntegrated", "IsReverseLookupZone", "IsSigned"])


VIEWS["DnsServerZone"] = ("table", ["ZoneName", "ZoneType", "IsAutoCreated", "IsDsIntegrated", "IsReverseLookupZone", "IsSigned"])


@cmdlet("Get-DnsServerZone", {"Name": "str", "ComputerName": "str"}, ["Name"], module=DNSM)
def _get_dnszone(ctx, a):
    host = _dns_host(ctx, a, "Get-DnsServerZone")
    zs = ctx.win["dns"].get("secondary", {}) if host == "DC02" else ctx.win["dns"]["zones"]
    m.record_evidence(ctx.win, "dns_zone", host=host, name=(a.get("name") or "*").lower())
    if a.get("name"):
        return [_zone_obj(a["name"], _zone(ctx, host, a["name"], "Get-DnsServerZone"))]
    return [_zone_obj(k, z) for k, z in zs.items()]


def _rec_obj(r: dict, zname: str) -> dict:
    rt = {"A": 1, "NS": 2, "CNAME": 5, "SOA": 6, "PTR": 12}.get(r["type"], 1)
    return _obj("DnsServerResourceRecord", HostName=r["name"], RecordType=r["type"], Type=rt, Timestamp=PSDate(r["ts"]) if r.get("ts") else "", TimeToLive=_ts_fmt(r.get("ttl", 3600) / 3600),
                RecordData=r["data"], ZoneName=zname)


VIEWS["DnsServerResourceRecord"] = ("table", ["HostName", "RecordType", "Type", "Timestamp", "TimeToLive", "RecordData"])


def _soa(z: dict, primary: str) -> dict:
    return {"name": "@", "type": "SOA", "data": f"[{z.get('serial', 1)}][{primary}.{m.DOMAIN}.][hostmaster.{m.DOMAIN}.]", "ttl": 3600, "ts": 0}


@cmdlet("Get-DnsServerResourceRecord", {"ZoneName": "str", "Name": "str", "RRType": "str", "ComputerName": "str"}, ["ZoneName"], mandatory=["ZoneName"], module=DNSM)
def _get_dnsrr(ctx, a):
    host = _dns_host(ctx, a, "Get-DnsServerResourceRecord")
    z = _zone(ctx, host, a["zonename"], "Get-DnsServerResourceRecord")
    if z.get("status") == "expired":
        raise PSError(f"Failed to get zone information for the zone '{a['zonename']}' on server '{host}'. The secondary zone has expired: it could not transfer from "
                      "its master (see the DNS Server event log, event 6527).", "Get-DnsServerResourceRecord", "InvalidOperation", "WIN32 9601")
    recs = [_soa(z, "dc01")] + z["records"]
    if a.get("name"):
        recs = [r for r in recs if fnmatch.fnmatch(r["name"].lower(), a["name"].lower())]
    if a.get("rrtype"):
        recs = [r for r in recs if r["type"].lower() == a["rrtype"].lower()]
    if a.get("name") and not recs:
        raise PSError(f"Failed to get the resource record '{a['name']}' in zone '{a['zonename']}' on server '{host}'. The record was not found.",
                      "Get-DnsServerResourceRecord", "ObjectNotFound", "WIN32 9701,Get-DnsServerResourceRecord")
    m.record_evidence(ctx.win, "dns_records", zone=a["zonename"].lower(), name=(a.get("name") or "*").lower())
    return [_rec_obj(r, a["zonename"]) for r in recs]


@cmdlet("Remove-DnsServerResourceRecord", {"ZoneName": "str", "Name": "str", "RRType": "str", "RecordData": "list", "Force": "sw", "ComputerName": "str"},
        ["ZoneName", "Name", "RRType", "RecordData"], pipeline="InputObject", mutating=True, module=DNSM)
def _remove_dnsrr(ctx, a):
    host = _dns_host(ctx, a, "Remove-DnsServerResourceRecord")
    targets: list[tuple[dict, dict]] = []
    if a.get("_pipe"):
        for o in a["_pipe"]:
            z = _zone(ctx, host, o["ZoneName"], "Remove-DnsServerResourceRecord")
            hit = [r for r in z["records"] if r["name"].lower() == o["HostName"].lower() and r["type"] == o["RecordType"] and r["data"] == o["RecordData"]]
            targets += [(z, r) for r in hit]
    else:
        for need in ("zonename", "name", "rrtype"):
            if need not in a:
                raise PSError(f"Cannot process command because of one or more missing mandatory parameters: {need}.", "Remove-DnsServerResourceRecord",
                              "InvalidArgument", "MissingMandatoryParameter")
        z = _zone(ctx, host, a["zonename"], "Remove-DnsServerResourceRecord")
        hit = [r for r in z["records"] if r["name"].lower() == a["name"].lower() and r["type"].lower() == a["rrtype"].lower()]
        if a.get("recorddata"):
            hit = [r for r in hit if r["data"].lower() in [x.lower() for x in a["recorddata"]]]
        elif len(hit) > 1:
            raise PSError(f"Multiple resource records named '{a['name']}' of type {a['rrtype']} exist in zone '{a['zonename']}'; specify -RecordData to choose which one to remove.",
                          "Remove-DnsServerResourceRecord", "InvalidArgument", "AmbiguousRecord")
        if not hit:
            raise PSError(f"Failed to get the resource record '{a['name']}' in zone '{a['zonename']}' on server '{host}'. The record was not found.",
                          "Remove-DnsServerResourceRecord", "ObjectNotFound", "WIN32 9701")
        targets = [(z, r) for r in hit]
    if not a.get("force"):
        raise PSError("Remove-DnsServerResourceRecord : confirmation required. Re-run with -Force to remove the record without a prompt (this console cannot answer prompts).",
                      "Remove-DnsServerResourceRecord", "OperationStopped")
    for z, r in targets:
        z["records"].remove(r)
        ctx.win.setdefault("dns_removed", []).append({"zone": next((k for k, v in ctx.win["dns"]["zones"].items() if v is z), ""), "name": r["name"], "type": r["type"],
                                                      "data": r["data"], "static": not r.get("ts")})
    return []


@cmdlet("Add-DnsServerResourceRecordA", {"ZoneName": "str", "Name": "str", "IPv4Address": "list", "TimeToLive": "str", "AgeRecord": "sw", "CreatePtr": "sw",
                                         "ComputerName": "str", "AllowUpdateAny": "sw"}, ["ZoneName", "Name", "IPv4Address"], mandatory=["ZoneName", "Name", "IPv4Address"],
        mutating=True, module=DNSM)
def _add_dnsrr_a(ctx, a):
    host = _dns_host(ctx, a, "Add-DnsServerResourceRecordA")
    z = _zone(ctx, host, a["zonename"], "Add-DnsServerResourceRecordA")
    for ip in a["ipv4address"]:
        if not m.valid_ip(ip):
            raise PSError(f"Cannot process argument transformation on parameter 'IPv4Address'. Cannot convert value \"{ip}\" to type \"System.Net.IPAddress\".",
                          "Add-DnsServerResourceRecordA", "InvalidData")
        z["records"].append({"name": a["name"], "type": "A", "data": ip, "ttl": 3600, "ts": ctx.win["clock"] if a.get("agerecord") else 0})
        ctx.win.setdefault("dns_added", []).append({"name": a["name"], "data": ip})
    return []


def _scav_obj(win: dict) -> dict:
    s = win["dns"]["scavenging"]
    return _obj("DnsServerScavenging", NoRefreshInterval=_ts_fmt(s["norefresh_h"]), RefreshInterval=_ts_fmt(s["refresh_h"]), ScavengingInterval=_ts_fmt(s["interval_h"]),
                ScavengingState=s["state"], LastScavengeTime=PSDate(s["last"]) if s["last"] else "")


VIEWS["DnsServerScavenging"] = ("list", ["NoRefreshInterval", "RefreshInterval", "ScavengingInterval", "ScavengingState", "LastScavengeTime"])


@cmdlet("Get-DnsServerScavenging", {"ComputerName": "str"}, module=DNSM)
def _get_scav(ctx, a):
    _dns_host(ctx, a, "Get-DnsServerScavenging")
    m.record_evidence(ctx.win, "dns_scavenging")
    return [_scav_obj(ctx.win)]


@cmdlet("Set-DnsServerScavenging", {"ScavengingState": "bool", "RefreshInterval": "str", "ScavengingInterval": "str", "NoRefreshInterval": "str", "ApplyOnAllZones": "sw",
                                    "ComputerName": "str", "PassThru": "sw"}, ["ScavengingState", "RefreshInterval", "ScavengingInterval", "NoRefreshInterval"],
        mutating=True, module=DNSM)
def _set_scav(ctx, a):
    _dns_host(ctx, a, "Set-DnsServerScavenging")
    s = ctx.win["dns"]["scavenging"]
    for key, field in (("refreshinterval", "refresh_h"), ("noRefreshinterval".lower(), "norefresh_h"), ("scavenginginterval", "interval_h")):
        if key in a:
            h = _timespan(a[key])
            if key != "scavenginginterval" and (h < 0 or h > 8760):
                raise PSError("The refresh interval must be between 0 and 8760 hours.", "Set-DnsServerScavenging", "InvalidArgument")
            if key == "scavenginginterval" and h > 365 * 24:
                raise PSError("The scavenging interval must be 365 days or less.", "Set-DnsServerScavenging", "InvalidArgument")
            s[field] = h
    if "scavengingstate" in a:
        s["state"] = a["scavengingstate"]
    if a.get("applyonallzones"):
        for z in ctx.win["dns"]["zones"].values():
            if z["type"] == "Primary":
                was = z["aging"]["enabled"]
                z["aging"].update(enabled=s["state"], refresh_h=s["refresh_h"], norefresh_h=s["norefresh_h"])
                if s["state"] and not was:
                    z["aging"]["avail"] = ctx.win["clock"] + (s["refresh_h"] + s["norefresh_h"]) * 3600
    ctx.win.setdefault("dns_settings_log", []).append({"scav": dict(s)})
    return [_scav_obj(ctx.win)] if a.get("passthru") else []


@cmdlet("Start-DnsServerScavenging", {"Force": "sw", "ComputerName": "str"}, mutating=True, module=DNSM)
def _start_scav(ctx, a):
    _dns_host(ctx, a, "Start-DnsServerScavenging")
    if not a.get("force"):
        raise PSError("Start-DnsServerScavenging : confirmation required; re-run with -Force.", "Start-DnsServerScavenging", "OperationStopped")
    m.dns_scavenge(ctx.win)
    return []


@cmdlet("Get-DnsServerZoneAging", {"Name": "str", "ComputerName": "str"}, ["Name"], mandatory=["Name"], module=DNSM)
def _get_zone_aging(ctx, a):
    host = _dns_host(ctx, a, "Get-DnsServerZoneAging")
    z = _zone(ctx, host, a["name"], "Get-DnsServerZoneAging")
    ag = z["aging"]
    m.record_evidence(ctx.win, "dns_zone_aging", zone=a["name"].lower())
    return [_obj("DnsServerZoneAging", ZoneName=a["name"], AgingEnabled=ag["enabled"], AvailForScavengeTime=PSDate(ag["avail"]) if ag.get("avail") else "",
                 NoRefreshInterval=_ts_fmt(ag["norefresh_h"]), RefreshInterval=_ts_fmt(ag["refresh_h"]), ScavengeServers="")]


VIEWS["DnsServerZoneAging"] = ("list", ["ZoneName", "AgingEnabled", "AvailForScavengeTime", "NoRefreshInterval", "RefreshInterval", "ScavengeServers"])


@cmdlet("Set-DnsServerZoneAging", {"Name": "str", "Aging": "bool", "RefreshInterval": "str", "NoRefreshInterval": "str", "ComputerName": "str", "PassThru": "sw"},
        ["Name"], mandatory=["Name"], mutating=True, module=DNSM)
def _set_zone_aging(ctx, a):
    host = _dns_host(ctx, a, "Set-DnsServerZoneAging")
    z = _zone(ctx, host, a["name"], "Set-DnsServerZoneAging")
    ag = z["aging"]
    for key, field in (("refreshinterval", "refresh_h"), ("norefreshinterval", "norefresh_h")):
        if key in a:
            h = _timespan(a[key])
            if h < 0 or h > 8760:
                raise PSError("The interval must be between 0 and 8760 hours.", "Set-DnsServerZoneAging", "InvalidArgument")
            ag[field] = h
    if "aging" in a:
        if a["aging"] and not ag["enabled"]:
            ag["avail"] = ctx.win["clock"] + (ag["refresh_h"] + ag["norefresh_h"]) * 3600
        ag["enabled"] = a["aging"]
    ctx.win.setdefault("dns_aging_log", []).append({"zone": a["name"], **ag})
    return []


@cmdlet("Set-DnsServerPrimaryZone", {"Name": "str", "SecureSecondaries": "str", "SecondaryServers": "list", "Notify": "str", "NotifyServers": "list",
                                     "DynamicUpdate": "str", "ComputerName": "str", "PassThru": "sw"}, ["Name"], mandatory=["Name"], mutating=True, module=DNSM)
def _set_primary_zone(ctx, a):
    host = _dns_host(ctx, a, "Set-DnsServerPrimaryZone")
    z = _zone(ctx, host, a["name"], "Set-DnsServerPrimaryZone")
    if z["type"] != "Primary":
        raise PSError(f"The zone '{a['name']}' is not a primary zone.", "Set-DnsServerPrimaryZone", "InvalidOperation")
    allowed = {"notransfer": "NoTransfer", "transferanyserver": "TransferAnyServer", "transfertozonenameserver": "TransferToZoneNameServer", "transfertosecureservers": "TransferToSecureServers"}
    if "securesecondaries" in a:
        k = a["securesecondaries"].lower()
        if k not in allowed:
            raise PSError(f"Cannot validate argument on parameter 'SecureSecondaries'. The argument \"{a['securesecondaries']}\" does not belong to the set "
                          "\"NoTransfer,TransferAnyServer,TransferToZoneNameServer,TransferToSecureServers\" specified by the ValidateSet attribute.", "Set-DnsServerPrimaryZone", "InvalidData")
        z["secure_secondaries"] = allowed[k]
    if "secondaryservers" in a:
        for ip in a["secondaryservers"]:
            if not m.valid_ip(ip):
                raise PSError(f"Cannot process argument transformation on parameter 'SecondaryServers'. Cannot convert value \"{ip}\" to type \"System.Net.IPAddress\".",
                              "Set-DnsServerPrimaryZone", "InvalidData")
        z["secondary_servers"] = a["secondaryservers"]
    if "notify" in a:
        if a["notify"].lower() not in ("nonotify", "notify", "notifyservers"):
            raise PSError("Cannot validate argument on parameter 'Notify'.", "Set-DnsServerPrimaryZone", "InvalidData")
        z["notify"] = {"nonotify": "NoNotify", "notify": "Notify", "notifyservers": "NotifyServers"}[a["notify"].lower()]
    if "notifyservers" in a:
        z["notify_servers"] = a["notifyservers"]
    if "dynamicupdate" in a:
        z["dynamic"] = a["dynamicupdate"]
    ctx.win.setdefault("dns_zone_changes", []).append({"zone": a["name"], "ss": z.get("secure_secondaries"), "servers": list(z.get("secondary_servers", []))})
    return []


def transfer_allowed(win: dict, zone_name: str, requester_ip: str) -> bool:
    z = m.zone(win, zone_name)
    mode = z.get("secure_secondaries", "NoTransfer")
    if mode == "TransferAnyServer":
        return True
    if mode == "TransferToSecureServers":
        return requester_ip in z.get("secondary_servers", [])
    if mode == "TransferToZoneNameServer":
        ns_hosts = [r["data"].rstrip(".").split(".")[0].lower() for r in z["records"] if r["type"] == "NS"]
        return any(m.host_obj(win, h) and m.host_obj(win, h)["ip"] == requester_ip for h in ns_hosts)
    return False


@cmdlet("Start-DnsServerZoneTransfer", {"Name": "str", "FullTransfer": "sw", "ComputerName": "str"}, ["Name"], mandatory=["Name"], mutating=True, module=DNSM)
def _start_zone_transfer(ctx, a):
    host = _dns_host(ctx, a, "Start-DnsServerZoneTransfer")
    if host != "DC02":
        raise PSError(f"The zone '{a['name']}' on {host} is a primary zone; zone transfers are started on the secondary server (-ComputerName DC02).",
                      "Start-DnsServerZoneTransfer", "InvalidOperation", "WIN32 9611")
    win = ctx.win
    sec = win["dns"].get("secondary", {}).get(a["name"].lower())
    z = m.zone(win, a["name"])
    if sec is None or z is None:
        raise PSError(f"Failed to get zone information for the zone '{a['name']}' on server '{host}'.", "Start-DnsServerZoneTransfer", "ObjectNotFound", "WIN32 9601")
    if transfer_allowed(win, a["name"], m.host_obj(win, "DC02")["ip"]):
        sec.update(status="running", serial=z["serial"], records=[dict(r) for r in z["records"]])
        m.add_event(win, "DC02", "DNS Server", 6527, "Information", "Microsoft-Windows-DNS-Server-Service", f"Zone {a['name']} was loaded after a successful zone transfer from 10.0.1.10.")
    else:
        m.add_event(win, "DC02", "DNS Server", 6525, "Warning", "Microsoft-Windows-DNS-Server-Service",
                    f"The DNS server received a zone transfer request for secondary zone {a['name']} that was refused by the master DNS server at 10.0.1.10.")
        m.add_event(win, "DC01", "DNS Server", 6525, "Warning", "Microsoft-Windows-DNS-Server-Service",
                    f"A zone transfer request from 10.0.1.11 for zone {a['name']} was refused because zone transfers to this server are not allowed.")
    return []


# ═══════════════════════════ DHCP Server ════════════════════════════════════════

DHCP = "DhcpServer"


def _dhcp(ctx: Ctx, a: dict, cmd: str) -> dict:
    _host(ctx, a.get("computername"))
    _need_module(ctx, DHCP, cmd)
    return ctx.win["dhcp"]


def _scope_obj(sid: str, sc: dict) -> dict:
    return _obj("DhcpServerv4Scope", ScopeId=sid, SubnetMask=sc["mask"], StartRange=sc["start"], EndRange=sc["end"], ActivatePolicies=True, Delay=0, Description="",
                LeaseDuration=_ts_fmt(sc["lease_h"]), MaxBootpClients=4294967295, Name=sc["name"], NapEnable=False, NapProfile="", State=sc["state"], SuperscopeName="", Type="Dhcp",
                _cols=["ScopeId", "SubnetMask", "Name", "State", "StartRange", "EndRange", "LeaseDuration"])


VIEWS["DhcpServerv4Scope"] = ("table", ["ScopeId", "SubnetMask", "Name", "State", "StartRange", "EndRange", "LeaseDuration"])


@cmdlet("Get-DhcpServerInDC", {"ComputerName": "str"}, module=DHCP)
def _get_dhcp_in_dc(ctx, a):
    d = _dhcp(ctx, a, "Get-DhcpServerInDC")
    m.record_evidence(ctx.win, "dhcp_in_dc")
    return [_obj("DhcpServerInDC", IPAddress=x["ip"], DnsName=x["dns"]) for x in d["dc_list"]]


VIEWS["DhcpServerInDC"] = ("table", ["IPAddress", "DnsName"])


@cmdlet("Add-DhcpServerInDC", {"DnsName": "str", "IPAddress": "str", "PassThru": "sw"}, ["DnsName", "IPAddress"], mutating=True, module=DHCP)
def _add_dhcp_in_dc(ctx, a):
    d = _dhcp(ctx, a, "Add-DhcpServerInDC")
    me = ctx.host
    dns = (a.get("dnsname") or f"{me.lower()}.{m.DOMAIN}")
    ip = a.get("ipaddress") or m.host_obj(ctx.win, me)["ip"]
    if ip != m.host_obj(ctx.win, me)["ip"] or dns.lower().split(".")[0] != me.lower():
        raise PSError(f"The DNS name and IP address do not match this server ({me.lower()}.{m.DOMAIN}, {m.host_obj(ctx.win, me)['ip']}); authorising another server's name would not authorise this one.",
                      "Add-DhcpServerInDC", "InvalidArgument", "DhcpServerMismatch")
    if not any(x["ip"] == ip for x in d["dc_list"]):
        d["dc_list"].append({"ip": ip, "dns": dns})
    d["authorized"] = True
    svc = m.find_service(ctx.world, me, "DHCPServer")
    if svc and svc["status"] == "running":
        d["service_aware"] = True
        m.add_event(ctx.win, me, "System", 1047, "Information", "Microsoft-Windows-DHCP-Server",
                    f"The DHCP service on the local machine has determined that it is authorized to start. It is servicing clients now.")
    return []


@cmdlet("Get-DhcpServerv4Scope", {"ScopeId": "str", "ComputerName": "str"}, ["ScopeId"], module=DHCP)
def _get_dhcp_scope(ctx, a):
    d = _dhcp(ctx, a, "Get-DhcpServerv4Scope")
    m.record_evidence(ctx.win, "dhcp_scope")
    if a.get("scopeid"):
        sc = d["scopes"].get(a["scopeid"])
        if not sc:
            raise PSError(f"Failed to get version 4 scope {a['scopeid']} on DHCP server {ctx.host.lower()}.{m.DOMAIN}.", "Get-DhcpServerv4Scope", "ObjectNotFound", "DHCP 20010")
        return [_scope_obj(a["scopeid"], sc)]
    return [_scope_obj(k, v) for k, v in d["scopes"].items()]


@cmdlet("Get-DhcpServerv4ScopeStatistics", {"ScopeId": "list", "ComputerName": "str"}, ["ScopeId"], module=DHCP)
def _get_dhcp_stats(ctx, a):
    d = _dhcp(ctx, a, "Get-DhcpServerv4ScopeStatistics")
    ids = a.get("scopeid") or list(d["scopes"].keys())
    out = []
    for sid in ids:
        sc = d["scopes"].get(sid)
        if not sc:
            raise PSError(f"Failed to get statistics for scope {sid}.", "Get-DhcpServerv4ScopeStatistics", "ObjectNotFound", "DHCP 20010")
        st = m.scope_stats(sc)
        out.append(_obj("DhcpServerv4ScopeStatistics", ScopeId=sid, Free=st["free"], InUse=st["in_use"], PercentageInUse=st["pct"], Reserved=len(sc.get("reservations", [])), Pending=0))
    m.record_evidence(ctx.win, "dhcp_stats")
    return out


VIEWS["DhcpServerv4ScopeStatistics"] = ("table", ["ScopeId", "Free", "InUse", "PercentageInUse", "Reserved", "Pending"])


@cmdlet("Get-DhcpServerv4Lease", {"ScopeId": "str", "ComputerName": "str", "IPAddress": "str"}, ["ScopeId"], module=DHCP)
def _get_dhcp_lease(ctx, a):
    d = _dhcp(ctx, a, "Get-DhcpServerv4Lease")
    sc = d["scopes"].get(a.get("scopeid", ""))
    if not sc:
        raise PSError("Failed to get leases: specify a valid -ScopeId.", "Get-DhcpServerv4Lease", "ObjectNotFound", "DHCP 20010")
    m.record_evidence(ctx.win, "dhcp_leases")
    return [_obj("DhcpServerv4Lease", IPAddress=ls["ip"], ScopeId=a["scopeid"], ClientId=ls["mac"], HostName=ls["name"], AddressState="Active",
                 LeaseExpiryTime=PSDate(ls["expires"])) for ls in sc.get("leases", [])]


VIEWS["DhcpServerv4Lease"] = ("table", ["IPAddress", "ScopeId", "ClientId", "HostName", "AddressState", "LeaseExpiryTime"])


@cmdlet("Remove-DhcpServerv4Lease", {"ScopeId": "str", "IPAddress": "list", "AllLeases": "sw", "ComputerName": "str"}, ["ScopeId"], mutating=True, module=DHCP)
def _remove_dhcp_lease(ctx, a):
    d = _dhcp(ctx, a, "Remove-DhcpServerv4Lease")
    if a.get("ipaddress"):
        for sc in d["scopes"].values():
            sc["leases"] = [ls for ls in sc.get("leases", []) if ls["ip"] not in a["ipaddress"]]
    elif a.get("scopeid") in d["scopes"] and a.get("allleases"):
        d["scopes"][a["scopeid"]]["leases"] = []
        ctx.win.setdefault("dhcp_leases_purged", []).append(a["scopeid"])
    else:
        raise PSError("Specify -IPAddress, or -ScopeId with -AllLeases.", "Remove-DhcpServerv4Lease", "InvalidArgument")
    return []


@cmdlet("Set-DhcpServerv4Scope", {"ScopeId": "str", "Name": "str", "StartRange": "str", "EndRange": "str", "LeaseDuration": "str", "State": "str", "ComputerName": "str"},
        ["ScopeId"], mandatory=["ScopeId"], mutating=True, module=DHCP)
def _set_dhcp_scope(ctx, a):
    d = _dhcp(ctx, a, "Set-DhcpServerv4Scope")
    sc = d["scopes"].get(a["scopeid"])
    if not sc:
        raise PSError(f"Failed to update scope {a['scopeid']}: the scope does not exist.", "Set-DhcpServerv4Scope", "ObjectNotFound", "DHCP 20010")
    start, end = a.get("startrange", sc["start"]), a.get("endrange", sc["end"])
    if not (m.valid_ip(start) and m.valid_ip(end)):
        raise PSError("Cannot process argument transformation: the range is not a valid IPv4 address.", "Set-DhcpServerv4Scope", "InvalidData")
    lo, hi = m.ip_to_int(start), m.ip_to_int(end)
    if lo > hi:
        raise PSError(f"Failed to update scope {a['scopeid']}: the start of the range must not be greater than the end.", "Set-DhcpServerv4Scope", "InvalidArgument", "DHCP 20007")
    net = m.ip_to_int(a["scopeid"])
    mask = m.ip_to_int(sc["mask"])
    if (lo & mask) != net or (hi & mask) != net or lo == net or hi == (net | (~mask & 0xFFFFFFFF)):
        raise PSError(f"Failed to update scope {a['scopeid']}: the specified IP address range is not valid for the subnet {a['scopeid']}/{sc['mask']} (it must stay inside the subnet and exclude the network and broadcast addresses).",
                      "Set-DhcpServerv4Scope", "InvalidArgument", "DHCP 20007")
    for sid, other in d["scopes"].items():
        if sid != a["scopeid"] and not (hi < m.ip_to_int(other["start"]) or lo > m.ip_to_int(other["end"])):
            raise PSError(f"Failed to update scope {a['scopeid']}: the specified IP address range conflicts with the existing range of scope {sid}.", "Set-DhcpServerv4Scope", "InvalidArgument", "DHCP 20010")
    if "state" in a:
        if a["state"].lower() not in ("active", "inactive"):
            raise PSError("Cannot validate argument on parameter 'State'. The argument does not belong to the set \"Active,InActive\".", "Set-DhcpServerv4Scope", "InvalidData")
        sc["state"] = "Active" if a["state"].lower() == "active" else "InActive"
    if "leaseduration" in a:
        h = _timespan(a["leaseduration"])
        if h <= 0:
            raise PSError("The lease duration must be greater than zero.", "Set-DhcpServerv4Scope", "InvalidArgument")
        sc["lease_h"] = h
    if "name" in a:
        sc["name"] = a["name"]
    sc["start"], sc["end"] = start, end
    ctx.win.setdefault("dhcp_scope_changes", []).append({"scope": a["scopeid"], "start": start, "end": end, "lease_h": sc["lease_h"]})
    return []


@cmdlet("Get-DhcpServerv4Reservation", {"ScopeId": "str", "ComputerName": "str"}, ["ScopeId"], module=DHCP)
def _get_dhcp_res(ctx, a):
    d = _dhcp(ctx, a, "Get-DhcpServerv4Reservation")
    sc = d["scopes"].get(a.get("scopeid", ""))
    if not sc:
        raise PSError("Failed to get reservations: specify a valid -ScopeId.", "Get-DhcpServerv4Reservation", "ObjectNotFound", "DHCP 20010")
    return [_obj("DhcpServerv4Reservation", IPAddress=r["ip"], ScopeId=a["scopeid"], ClientId=r["mac"], Name=r["name"], Type="Dhcp", Description="") for r in sc.get("reservations", [])]


VIEWS["DhcpServerv4Reservation"] = ("table", ["IPAddress", "ScopeId", "ClientId", "Name", "Type", "Description"])


@cmdlet("Get-DhcpServerv4ExclusionRange", {"ScopeId": "str", "ComputerName": "str"}, ["ScopeId"], module=DHCP)
def _get_dhcp_excl(ctx, a):
    d = _dhcp(ctx, a, "Get-DhcpServerv4ExclusionRange")
    sc = d["scopes"].get(a.get("scopeid", ""))
    if not sc:
        raise PSError("Failed to get exclusion ranges: specify a valid -ScopeId.", "Get-DhcpServerv4ExclusionRange", "ObjectNotFound", "DHCP 20010")
    return [_obj("DhcpServerv4ExclusionRange", ScopeId=a["scopeid"], StartRange=x[0], EndRange=x[1]) for x in sc.get("exclusions", [])]


VIEWS["DhcpServerv4ExclusionRange"] = ("table", ["ScopeId", "StartRange", "EndRange"])


# ═══════════════════════════ Group Policy ═══════════════════════════════════════

GP = "GroupPolicy"


def _gpos(ctx: Ctx) -> list[dict]:
    return ctx.world.setdefault("group_policy", {"gpos": [], "containers": []})["gpos"]


def _need_gpo(ctx: Ctx, name: str, cmd: str) -> dict:
    g = next((x for x in _gpos(ctx) if x["name"].lower() == (name or "").lower() or x["id"].lower() == (name or "").lower()), None)
    if not g:
        raise PSError(f"The GPO '{name}' was not found in domain '{m.DOMAIN}'.", cmd, "ObjectNotFound", "GpoWithNameNotFound,Microsoft.GroupPolicy.Commands." + cmd.replace("-", "") + "Command")
    return g


def _gpo_obj(g: dict) -> dict:
    return _obj("Gpo", DisplayName=g["name"], DomainName=m.DOMAIN, Owner=f"{m.NETBIOS}\\Domain Admins", Id=_guid("gpo-" + g["id"]),
                GpoStatus="AllSettingsEnabled" if g.get("status") == "Enabled" else "AllSettingsDisabled", Description="", CreationTime=PSDate(m.T0 - 400 * m.DAY),
                ModificationTime=PSDate(m.T0 - 30 * m.DAY), UserVersion="AD Version: 0, SysVol Version: 0", ComputerVersion="AD Version: 3, SysVol Version: 3", WmiFilter="")


VIEWS["Gpo"] = ("list", ["DisplayName", "DomainName", "Owner", "Id", "GpoStatus", "Description", "CreationTime", "ModificationTime", "UserVersion", "ComputerVersion", "WmiFilter"])


@cmdlet("Get-GPO", {"Name": "str", "All": "sw", "Guid": "str", "Domain": "str", "Server": "str"}, ["Name"], module=GP)
def _get_gpo(ctx, a):
    _need_module(ctx, GP, "Get-GPO")
    m.record_evidence(ctx.win, "gpo_query", name=(a.get("name") or "*").lower())
    if a.get("name"):
        return [_gpo_obj(_need_gpo(ctx, a["name"], "Get-GPO"))]
    if a.get("all"):
        return [_gpo_obj(g) for g in _gpos(ctx)]
    raise PSError("Parameter set cannot be resolved using the specified named parameters (use -Name or -All).", "Get-GPO", "InvalidArgument", "AmbiguousParameterSet")


LEVEL_ORDER = {"None": 0, "GpoRead": 1, "GpoApply": 2, "GpoEdit": 3, "GpoEditDeleteModifySecurity": 4}


def _perm_name(p: str) -> str:
    return {"authenticated users": "Authenticated Users", "domain computers": "Domain Computers"}.get(p.lower(), p)


@cmdlet("Get-GPPermission", {"Name": "str", "All": "sw", "TargetName": "str", "TargetType": "str", "Guid": "str", "Domain": "str", "Server": "str"}, ["Name"], module=GP)
def _get_gppermission(ctx, a):
    _need_module(ctx, GP, "Get-GPPermission")
    g = _need_gpo(ctx, a.get("name", ""), "Get-GPPermission")
    m.record_evidence(ctx.win, "gpo_permission", name=g["name"].lower())
    perms = g.get("permissions", [])
    if a.get("targetname"):
        perms = [p for p in perms if p["principal"].lower() == a["targetname"].lower()]
        if not perms:
            raise PSError(f"The security principal '{a['targetname']}' has no permissions on the GPO '{g['name']}'.", "Get-GPPermission", "ObjectNotFound", "PermissionNotFound")
    return [_obj("GPPermission", Trustee=_perm_name(p["principal"]), TrusteeType=p.get("type", "Group"), Permission=p["level"], Inherited=False) for p in perms]


VIEWS["GPPermission"] = ("list", ["Trustee", "TrusteeType", "Permission", "Inherited"])


@cmdlet("Set-GPPermission", {"Name": "str", "Guid": "str", "All": "sw", "PermissionLevel": "str", "TargetName": "str", "TargetType": "str", "Replace": "sw",
                             "DomainName": "str", "Server": "str"}, ["Name"], mandatory=["PermissionLevel", "TargetName", "TargetType"], mutating=True, module=GP)
def _set_gppermission(ctx, a):
    _need_module(ctx, GP, "Set-GPPermission")
    g = _need_gpo(ctx, a.get("name", ""), "Set-GPPermission")
    lvl = next((k for k in LEVEL_ORDER if k.lower() == a["permissionlevel"].lower()), None)
    if lvl is None:
        raise PSError(f"Cannot validate argument on parameter 'PermissionLevel'. The argument \"{a['permissionlevel']}\" does not belong to the set specified by the ValidateSet attribute. "
                      "(This lab console models None, GpoRead, GpoApply, GpoEdit and GpoEditDeleteModifySecurity.)", "Set-GPPermission", "InvalidData")
    ttype = next((t for t in ("Computer", "User", "Group") if t.lower() == a["targettype"].lower()), None)
    if ttype is None:
        raise PSError(f"Cannot validate argument on parameter 'TargetType'. The argument \"{a['targettype']}\" does not belong to the set \"Computer,User,Group\".", "Set-GPPermission", "InvalidData")
    name = a["targetname"].split("\\")[-1]
    perms = g.setdefault("permissions", [])
    cur = next((p for p in perms if p["principal"].lower() == name.lower()), None)
    if lvl == "None":
        g["permissions"] = [p for p in perms if p["principal"].lower() != name.lower()]
    elif cur is None:
        perms.append({"principal": name, "type": ttype, "level": lvl})
    elif a.get("replace") or LEVEL_ORDER[lvl] > LEVEL_ORDER[cur["level"]]:
        cur["level"] = lvl
    ctx.win.setdefault("gpo_perm_changes", []).append({"gpo": g["name"], "who": name, "level": lvl})
    return [_gpo_obj(g)]


def _target_path(target: str) -> str:
    parts = [p.strip() for p in target.split(",")]
    ous = [p[3:] for p in parts if p.upper().startswith("OU=")]
    if not ous:
        if parts and parts[0].upper().startswith("CN="):
            return f"{m.DOMAIN}/{parts[0][3:]}"
        return m.DOMAIN
    return m.DOMAIN + "/" + "/".join(reversed(ous))


@cmdlet("Get-GPInheritance", {"Target": "str", "Domain": "str", "Server": "str"}, ["Target"], mandatory=["Target"], module=GP)
def _get_gpinheritance(ctx, a):
    _need_module(ctx, GP, "Get-GPInheritance")
    path = _target_path(a["target"])
    gp = ctx.world.setdefault("group_policy", {"gpos": [], "containers": []})
    chain = m.containers_chain(path)
    low = [c.lower() for c in chain]
    blocked = any((c.get("path") or "").strip("/").lower() == path.lower() and c.get("block_inheritance") for c in gp.get("containers", []))

    def link(g, tgt):
        order = int(g.get("link_order", 1))
        return {"DisplayName": g["name"], "Enabled": g.get("link_enabled", True) is not False, "Enforced": bool(g.get("enforced")), "Order": order, "Target": tgt, "GpoId": _guid("gpo-" + g["id"])}
    direct = sorted([link(g, a["target"]) for g in gp["gpos"] if path.lower() in [l.strip("/").lower() for l in g.get("links", [])]], key=lambda x: x["Order"])
    inherited = []
    for g in gp["gpos"]:
        for l in g.get("links", []):
            if l.strip("/").lower() in low and l.strip("/").lower() != path.lower() and (not blocked or g.get("enforced")):
                inherited.append(link(g, l))
    m.record_evidence(ctx.win, "gp_inheritance", path=path.lower())
    return [_obj("GpoInheritanceInfo", Name=path.rsplit("/", 1)[-1], ContainerType="OU" if "/" in path else "Domain", Path=a["target"], GpoInheritanceBlocked=blocked,
                 GpoLinks=direct, InheritedGpoLinks=inherited)]


VIEWS["GpoInheritanceInfo"] = ("list", ["Name", "ContainerType", "Path", "GpoInheritanceBlocked", "GpoLinks", "InheritedGpoLinks"])


def _yesno(v) -> bool:
    s = str(v).lower()
    if s not in ("yes", "no"):
        raise PSError(f"Cannot validate argument on parameter. The argument \"{v}\" does not belong to the set \"Yes,No\" specified by the ValidateSet attribute.", "Set-GPLink", "InvalidData")
    return s == "yes"


@cmdlet("Set-GPLink", {"Name": "str", "Guid": "str", "Target": "str", "LinkEnabled": "str", "Enforced": "str", "Order": "int", "Domain": "str", "Server": "str"},
        ["Name"], mandatory=["Target"], mutating=True, module=GP)
def _set_gplink(ctx, a):
    _need_module(ctx, GP, "Set-GPLink")
    g = _need_gpo(ctx, a.get("name", ""), "Set-GPLink")
    path = _target_path(a["target"])
    if path.lower() not in [l.strip("/").lower() for l in g.get("links", [])]:
        raise PSError(f"The GPO '{g['name']}' is not linked to '{a['target']}'.", "Set-GPLink", "ObjectNotFound", "GpoLinkNotFound")
    if "linkenabled" in a:
        g["link_enabled"] = _yesno(a["linkenabled"])
    if "enforced" in a:
        g["enforced"] = _yesno(a["enforced"])
        ctx.win.setdefault("gpo_enforced_changes", []).append({"gpo": g["name"], "enforced": g["enforced"]})
    if "order" in a:
        if a["order"] < 1:
            raise PSError("Cannot validate argument on parameter 'Order'. The argument must be 1 or greater.", "Set-GPLink", "InvalidData")
        peers = [x for x in _gpos(ctx) if path.lower() in [l.strip("/").lower() for l in x.get("links", [])] and x is not g]
        taken = sorted(int(x.get("link_order", 1)) for x in peers)
        for x in sorted(peers, key=lambda x: int(x.get("link_order", 1))):
            if int(x.get("link_order", 1)) >= a["order"] and a["order"] in taken:
                x["link_order"] = int(x.get("link_order", 1)) + 1
        g["link_order"] = a["order"]
    return [_obj("GpoLink", GpoId=_guid("gpo-" + g["id"]), DisplayName=g["name"], Enabled=g.get("link_enabled", True) is not False, Enforced=bool(g.get("enforced")),
                 Target=a["target"], Order=int(g.get("link_order", 1)))]


VIEWS["GpoLink"] = ("list", ["GpoId", "DisplayName", "Enabled", "Enforced", "Target", "Order"])


@cmdlet("New-GPLink", {"Name": "str", "Target": "str", "LinkEnabled": "str", "Enforced": "str", "Order": "int", "Domain": "str", "Server": "str"}, ["Name"],
        mandatory=["Target"], mutating=True, module=GP)
def _new_gplink(ctx, a):
    _need_module(ctx, GP, "New-GPLink")
    g = _need_gpo(ctx, a.get("name", ""), "New-GPLink")
    path = _target_path(a["target"])
    if path.lower() in [l.strip("/").lower() for l in g.get("links", [])]:
        raise PSError(f"The GPO '{g['name']}' is already linked to '{a['target']}'.", "New-GPLink", "InvalidOperation", "GpoLinkExists")
    g.setdefault("links", []).append(path)
    if "enforced" in a:
        g["enforced"] = _yesno(a["enforced"])
    return []


@cmdlet("Remove-GPLink", {"Name": "str", "Target": "str", "Domain": "str", "Server": "str"}, ["Name"], mandatory=["Target"], mutating=True, module=GP)
def _remove_gplink(ctx, a):
    _need_module(ctx, GP, "Remove-GPLink")
    g = _need_gpo(ctx, a.get("name", ""), "Remove-GPLink")
    path = _target_path(a["target"])
    before = len(g.get("links", []))
    g["links"] = [l for l in g.get("links", []) if l.strip("/").lower() != path.lower()]
    if len(g["links"]) == before:
        raise PSError(f"The GPO '{g['name']}' is not linked to '{a['target']}'.", "Remove-GPLink", "ObjectNotFound", "GpoLinkNotFound")
    ctx.win.setdefault("gpo_unlinks", []).append({"gpo": g["name"], "target": path})
    return []


@cmdlet("Remove-GPO", {"Name": "str", "Guid": "str", "Domain": "str", "Server": "str"}, ["Name"], mutating=True, module=GP)
def _remove_gpo(ctx, a):
    _need_module(ctx, GP, "Remove-GPO")
    g = _need_gpo(ctx, a.get("name", ""), "Remove-GPO")
    ctx.world["group_policy"]["gpos"] = [x for x in _gpos(ctx) if x is not g]
    ctx.win.setdefault("gpo_deleted", []).append(g["name"])
    return []


@cmdlet("Invoke-GPUpdate", {"Computer": "str", "Force": "sw", "Target": "str", "RandomDelayInMinutes": "int", "Boot": "sw", "Logoff": "sw"}, ["Computer"],
        mutating=True, module=GP)
def _invoke_gpupdate(ctx, a):
    _need_module(ctx, GP, "Invoke-GPUpdate")
    comp = a.get("computer")
    if not comp:
        raise PSError("Invoke-GPUpdate : specify -Computer (this lab console schedules the refresh on a remote computer).", "Invoke-GPUpdate", "InvalidArgument")
    hn = _host(ctx, comp)
    if hn not in ctx.win["computers"]:
        raise PSError(f"The computer '{comp}' is not a Group Policy client in this lab.", "Invoke-GPUpdate", "InvalidOperation")
    m.gpupdate(ctx.world, hn)
    m.record_evidence(ctx.win, "gpupdate", host=hn)
    return []


# ═══════════════════════════ SMB shares / ACL ═══════════════════════════════════

def _shares(ctx: Ctx) -> dict:
    return {k: v for k, v in ctx.win["shares"].items() if v["host"].lower() == ctx.host.lower()}


@cmdlet("Get-SmbShare", {"Name": "str"}, ["Name"])
def _get_smbshare(ctx, a):
    sh = _shares(ctx)
    if a.get("name"):
        if a["name"] not in sh:
            raise PSError(f"No MSFT_SmbShare objects found with property 'Name' equal to '{a['name']}'.  Verify the value of the property and retry.", "Get-SmbShare", "ObjectNotFound",
                          "CmdletizationQuery_NotFound_Name,Get-SmbShare")
        sh = {a["name"]: sh[a["name"]]}
    return [_obj("SmbShare", Name=k, ScopeName="*", Path=v["path"], Description=v.get("desc", "")) for k, v in sh.items()]


VIEWS["SmbShare"] = ("table", ["Name", "ScopeName", "Path", "Description"])


def _need_share(ctx: Ctx, name: str, cmd: str) -> dict:
    sh = _shares(ctx).get(name)
    if sh is None:
        raise PSError(f"No MSFT_SmbShare objects found with property 'Name' equal to '{name}'.  Verify the value of the property and retry.", cmd, "ObjectNotFound",
                      f"CmdletizationQuery_NotFound_Name,{cmd}")
    return sh


def _share_access_objs(name: str, sh: dict) -> list[dict]:
    return [_obj("SmbShareAccessControlEntry", Name=name, ScopeName="*", AccountName=p["account"], AccessControlType=p["type"], AccessRight=p["right"]) for p in sh["perms"]]


VIEWS["SmbShareAccessControlEntry"] = ("table", ["Name", "ScopeName", "AccountName", "AccessControlType", "AccessRight"])


@cmdlet("Get-SmbShareAccess", {"Name": "str"}, ["Name"], mandatory=["Name"])
def _get_smbshareaccess(ctx, a):
    sh = _need_share(ctx, a["name"], "Get-SmbShareAccess")
    m.record_evidence(ctx.win, "share_access", name=a["name"].lower())
    return _share_access_objs(a["name"], sh)


@cmdlet("Grant-SmbShareAccess", {"Name": "str", "AccountName": "list", "AccessRight": "str", "Force": "sw"}, ["Name"], mandatory=["Name"], mutating=True)
def _grant_smbshareaccess(ctx, a):
    sh = _need_share(ctx, a["name"], "Grant-SmbShareAccess")
    right = next((r for r in ("Full", "Change", "Read") if r.lower() == (a.get("accessright") or "").lower()), None)
    if right is None:
        raise PSError("Cannot validate argument on parameter 'AccessRight'. The argument does not belong to the set \"Full,Change,Read\" specified by the ValidateSet attribute.", "Grant-SmbShareAccess", "InvalidData")
    if not a.get("force"):
        raise PSError("Grant-SmbShareAccess : confirmation required; re-run with -Force (this console cannot answer prompts).", "Grant-SmbShareAccess", "OperationStopped")
    for acct in a.get("accountname") or []:
        sh["perms"] = [p for p in sh["perms"] if not (p["account"].split("\\")[-1].lower() == acct.split("\\")[-1].lower() and p["type"] == "Allow")]
        sh["perms"].append({"account": acct if "\\" in acct else f"{m.NETBIOS}\\{acct}" if acct not in ("Everyone",) else acct, "type": "Allow", "right": right})
        ctx.win.setdefault("share_grants", []).append({"share": a["name"], "account": acct, "right": right})
    return _share_access_objs(a["name"], sh)


@cmdlet("Revoke-SmbShareAccess", {"Name": "str", "AccountName": "list", "Force": "sw"}, ["Name"], mandatory=["Name"], mutating=True)
def _revoke_smbshareaccess(ctx, a):
    sh = _need_share(ctx, a["name"], "Revoke-SmbShareAccess")
    if not a.get("force"):
        raise PSError("Revoke-SmbShareAccess : confirmation required; re-run with -Force.", "Revoke-SmbShareAccess", "OperationStopped")
    for acct in a.get("accountname") or []:
        sh["perms"] = [p for p in sh["perms"] if p["account"].split("\\")[-1].lower() != acct.split("\\")[-1].lower()]
        ctx.win.setdefault("share_revokes", []).append({"share": a["name"], "account": acct})
    return _share_access_objs(a["name"], sh)


@cmdlet("Get-Acl", {"Path": "str"}, ["Path"], mandatory=["Path"])
def _get_acl(ctx, a):
    p = a["path"].rstrip("\\")
    acl = ctx.win["acl"].get(p)
    if acl is None:
        raise PSError(f"Cannot find path '{p}' because it does not exist.", "Get-Acl", "ObjectNotFound", "GetAclCommandPathNotFound,Microsoft.PowerShell.Commands.GetAclCommand")
    flag = {"FullControl": "FullControl", "Modify": "Modify, Synchronize", "Read": "Read, Synchronize", "ReadAndExecute": "ReadAndExecute, Synchronize", "Write": "Write, Synchronize"}
    rules = []
    for ace in acl["aces"]:
        who = ace["principal"] if "\\" in ace["principal"] else (f"{m.NETBIOS}\\{ace['principal']}" if ace["principal"] not in ("Everyone",) else ace["principal"])
        rules.append(_obj("FileSystemAccessRule", FileSystemRights=flag.get(ace["rights"], ace["rights"]), AccessControlType=ace["type"], IdentityReference=who,
                          IsInherited=bool(ace.get("inherited")), Name=f"{who} {ace['type']} {ace['rights']}"))
    m.record_evidence(ctx.win, "acl", path=p)
    return [_obj("DirectorySecurity", Path=f"Microsoft.PowerShell.Core\\FileSystem::{p}", Owner="BUILTIN\\Administrators", Access=rules, _cols=["Path", "Owner", "Access"])]


VIEWS["FileSystemAccessRule"] = ("table", ["FileSystemRights", "AccessControlType", "IdentityReference", "IsInherited"])
VIEWS["DirectorySecurity"] = ("table", ["Path", "Owner", "Access"])


# ═══════════════════════════ Windows Defender Firewall ══════════════════════════

NS = "NetSecurity"


def _rule_obj(r: dict) -> dict:
    return _obj("NetFirewallRule", Name=r["name"], DisplayName=r["display"], Description=r.get("desc", r["display"]), DisplayGroup=r.get("group", ""), Group=r.get("group", ""),
                Enabled=bool(r["enabled"]), Profile=", ".join(r["profiles"]), Direction=r["direction"], Action=r["action"], Owner="", PrimaryStatus="OK", Status="The rule was parsed successfully from the store.",
                _cols=["Name", "DisplayName", "Description", "DisplayGroup", "Group", "Enabled", "Profile", "Direction", "Action"])


VIEWS["NetFirewallRule"] = ("list", ["Name", "DisplayName", "Description", "DisplayGroup", "Group", "Enabled", "Profile", "Direction", "Action"])


def _rules(ctx: Ctx, a: dict, cmd: str) -> list[dict]:
    if m.host_name(ctx.win, ctx.host) != ctx.world["computer_name"]:
        raise PSError(f"{cmd} : the firewall of {ctx.host} is not modelled in this lab (run it on {ctx.world['computer_name']}).", cmd, "NotImplemented")
    rules = ctx.win["firewall"]["rules"]
    sel = list(rules)
    if a.get("displayname"):
        sel = [r for r in sel if fnmatch.fnmatch(r["display"].lower(), a["displayname"].lower())]
    if a.get("displaygroup"):
        sel = [r for r in sel if fnmatch.fnmatch(r.get("group", "").lower(), a["displaygroup"].lower())]
    if a.get("name"):
        sel = [r for r in sel if fnmatch.fnmatch(r["name"].lower(), a["name"].lower())]
    if a.get("enabled"):
        sel = [r for r in sel if str(r["enabled"]).lower() == str(a["enabled"]).lower()]
    if a.get("direction"):
        sel = [r for r in sel if r["direction"].lower() == a["direction"].lower()]
    if a.get("action"):
        sel = [r for r in sel if r["action"].lower() == a["action"].lower()]
    for o in a.get("_pipe") or []:
        if isinstance(o, dict) and o.get("Name"):
            sel = [r for r in sel if r["name"] == o["Name"]] if (a.get("displayname") or a.get("displaygroup") or a.get("name") or a.get("enabled") or a.get("direction") or a.get("action")) else sel
    if a.get("_pipe") and not any(a.get(k) for k in ("displayname", "displaygroup", "name", "enabled", "direction", "action")):
        names = {o["Name"] for o in a["_pipe"] if isinstance(o, dict) and o.get("Name")}
        sel = [r for r in rules if r["name"] in names]
    return sel


_FW = {"DisplayName": "str", "DisplayGroup": "str", "Name": "str", "Enabled": "str", "Direction": "str", "Action": "str", "PolicyStore": "str"}


@cmdlet("Get-NetFirewallRule", dict(_FW), [], module="")
def _get_fwrule(ctx, a):
    sel = _rules(ctx, a, "Get-NetFirewallRule")
    if (a.get("displayname") or a.get("name")) and not sel and "*" not in (a.get("displayname") or a.get("name")):
        raise PSError(f"No MSFT_NetFirewallRule objects found with property 'DisplayName' equal to '{a.get('displayname') or a.get('name')}'.  Verify the value of the property and retry.",
                      "Get-NetFirewallRule", "ObjectNotFound", "CmdletizationQuery_NotFound_DisplayName,Get-NetFirewallRule")
    m.record_evidence(ctx.win, "fw_rules", group=(a.get("displaygroup") or "").lower(), name=(a.get("displayname") or "").lower())
    return [_rule_obj(r) for r in sel]


def _filters(ctx: Ctx, a: dict, kind: str) -> list[dict]:
    rules = ctx.win["firewall"]["rules"]
    # a piped rule arrives as the parameter's value: an object, or several of them
    named = a.get("associatednetfirewallrule")
    given = [*(a.get("_pipe") or []), *(named if isinstance(named, list) else [named])]
    names = {o.get("Name") if isinstance(o, dict) else o for o in given} - {None, ""}
    sel = [r for r in rules if r["name"] in names] if names else rules
    m.record_evidence(ctx.win, "fw_filters", filter=kind)
    if kind == "port":
        return [_obj("NetFirewallPortFilter", Protocol=r.get("protocol", "TCP"), LocalPort=str(r.get("local_port", "Any")), RemotePort="Any", IcmpType="Any", DynamicTarget="Any", Name=r["name"],
                     _cols=["Protocol", "LocalPort", "RemotePort", "IcmpType", "DynamicTarget"]) for r in sel]
    return [_obj("NetFirewallAddressFilter", LocalAddress="Any", RemoteAddress=r.get("remote", "Any"), Name=r["name"], _cols=["LocalAddress", "RemoteAddress"]) for r in sel]


VIEWS["NetFirewallPortFilter"] = ("list", ["Protocol", "LocalPort", "RemotePort", "IcmpType", "DynamicTarget"])
VIEWS["NetFirewallAddressFilter"] = ("list", ["LocalAddress", "RemoteAddress"])


@cmdlet("Get-NetFirewallPortFilter", {"AssociatedNetFirewallRule": "str", "PolicyStore": "str"}, [], pipeline="AssociatedNetFirewallRule", module="")
def _get_portfilter(ctx, a):
    return _filters(ctx, a, "port")


@cmdlet("Get-NetFirewallAddressFilter", {"AssociatedNetFirewallRule": "str", "PolicyStore": "str"}, [], pipeline="AssociatedNetFirewallRule", module="")
def _get_addrfilter(ctx, a):
    return _filters(ctx, a, "address")


@cmdlet("Enable-NetFirewallRule", dict(_FW), [], pipeline="InputObject", mutating=True)
def _enable_fw(ctx, a):
    sel = _rules(ctx, a, "Enable-NetFirewallRule")
    if not sel:
        raise PSError("No MSFT_NetFirewallRule objects found with the specified selection. Verify the value and retry.", "Enable-NetFirewallRule", "ObjectNotFound", "CmdletizationQuery_NotFound")
    for r in sel:
        r["enabled"] = True
        ctx.win.setdefault("fw_changes", []).append({"rule": r["name"], "enabled": True})
    return []


@cmdlet("Disable-NetFirewallRule", dict(_FW), [], pipeline="InputObject", mutating=True)
def _disable_fw(ctx, a):
    sel = _rules(ctx, a, "Disable-NetFirewallRule")
    if not sel:
        raise PSError("No MSFT_NetFirewallRule objects found with the specified selection. Verify the value and retry.", "Disable-NetFirewallRule", "ObjectNotFound", "CmdletizationQuery_NotFound")
    for r in sel:
        r["enabled"] = False
        ctx.win.setdefault("fw_changes", []).append({"rule": r["name"], "enabled": False})
    return []


@cmdlet("Remove-NetFirewallRule", dict(_FW), [], pipeline="InputObject", mutating=True)
def _remove_fw(ctx, a):
    sel = _rules(ctx, a, "Remove-NetFirewallRule")
    if not sel:
        raise PSError("No MSFT_NetFirewallRule objects found with the specified selection. Verify the value and retry.", "Remove-NetFirewallRule", "ObjectNotFound", "CmdletizationQuery_NotFound")
    for r in sel:
        ctx.win["firewall"]["rules"].remove(r)
        ctx.win.setdefault("fw_removed", []).append({"rule": r["name"], "group": r.get("group", ""), "action": r["action"]})
    return []


@cmdlet("Set-NetFirewallRule", dict(_FW, RemoteAddress="list", NewDisplayName="str", LocalPort="list", Profile="list"), [], pipeline="InputObject", mutating=True)
def _set_fw(ctx, a):
    sel = _rules(ctx, a, "Set-NetFirewallRule")
    if not sel:
        raise PSError("No MSFT_NetFirewallRule objects found with the specified selection. Verify the value and retry.", "Set-NetFirewallRule", "ObjectNotFound", "CmdletizationQuery_NotFound")
    for r in sel:
        if "remoteaddress" in a:
            r["remote"] = ",".join(a["remoteaddress"]) if len(a["remoteaddress"]) > 1 else a["remoteaddress"][0]
        if "enabled" in a:
            r["enabled"] = str(a["enabled"]).lower() in ("true", "$true")
        if "action" in a:
            r["action"] = a["action"].title()
        if "localport" in a:
            r["local_port"] = a["localport"][0]
        if "profile" in a:
            r["profiles"] = [p.title() for p in a["profile"]]
        ctx.win.setdefault("fw_changes", []).append({"rule": r["name"], "remote": r.get("remote"), "enabled": r["enabled"], "profiles": list(r["profiles"])})
    return []


@cmdlet("New-NetFirewallRule", {"DisplayName": "str", "Direction": "str", "Action": "str", "Protocol": "str", "LocalPort": "list", "RemoteAddress": "list", "Profile": "list",
                                "Enabled": "str", "Group": "str", "Description": "str"}, [], mandatory=["DisplayName"], mutating=True)
def _new_fw(ctx, a):
    rules = ctx.win["firewall"]["rules"]
    if any(r["display"].lower() == a["displayname"].lower() for r in rules):
        raise PSError(f"New-NetFirewallRule : Cannot create a file when that file already exists. (a rule named '{a['displayname']}' exists)", "New-NetFirewallRule", "ResourceExists", "Windows System Error 183")
    rule = {"name": uuid.uuid4().hex[:8].upper(), "display": a["displayname"], "group": a.get("group", ""), "enabled": str(a.get("enabled", "True")).lower() in ("true", "$true"),
            "direction": (a.get("direction") or "Inbound").title(), "action": (a.get("action") or "Allow").title(), "protocol": (a.get("protocol") or "Any").upper(),
            "local_port": (a.get("localport") or ["Any"])[0], "remote": (a.get("remoteaddress") or ["Any"])[0], "profiles": [p.title() for p in (a.get("profile") or ["Any"])]}
    if rule["profiles"] == ["Any"]:
        rule["profiles"] = ["Domain", "Private", "Public"]
    rules.append(rule)
    ctx.win.setdefault("fw_new", []).append(dict(rule))
    return [_rule_obj(rule)]


@cmdlet("Get-NetFirewallProfile", {"Name": "list"}, ["Name"])
def _get_fwprofile(ctx, a):
    return [_obj("NetFirewallProfile", Name=k, Enabled=v, _cols=["Name", "Enabled"]) for k, v in ctx.win["firewall"]["profiles"].items()
            if not a.get("name") or k.lower() in [n.lower() for n in a["name"]]]


VIEWS["NetFirewallProfile"] = ("list", ["Name", "Enabled"])


@cmdlet("Set-NetFirewallProfile", {"Name": "list", "Profile": "list", "Enabled": "str"}, ["Name"], mutating=True)
def _set_fwprofile(ctx, a):
    names = a.get("profile") or a.get("name") or []
    for n in names:
        k = next((p for p in ctx.win["firewall"]["profiles"] if p.lower() == n.lower()), None)
        if not k:
            raise PSError(f"Cannot validate argument on parameter 'Profile'. The argument \"{n}\" does not belong to the set \"Any,Domain,Private,Public\".", "Set-NetFirewallProfile", "InvalidData")
        ctx.win["firewall"]["profiles"][k] = str(a.get("enabled", "True")).lower() in ("true", "$true")
        ctx.win.setdefault("fw_profile_changes", []).append({"profile": k, "enabled": ctx.win["firewall"]["profiles"][k]})
    return []


RDP_KEY = "HKLM:\\System\\CurrentControlSet\\Control\\Terminal Server\\fDenyTSConnections"
RDP_PATH = "hklm:\\system\\currentcontrolset\\control\\terminal server"


@cmdlet("Get-ItemProperty", {"Path": "str", "Name": "list"}, ["Path", "Name"], mandatory=["Path"])
def _get_itemproperty(ctx, a):
    p = a["path"].rstrip("\\")
    if p.lower() != RDP_PATH:
        raise PSError(f"Cannot find path '{a['path']}' because it does not exist. (This lab host models only the registry values its lab uses.)", "Get-ItemProperty", "ObjectNotFound",
                      "PathNotFound,Microsoft.PowerShell.Commands.GetItemPropertyCommand")
    val = ctx.win["registry"].get(RDP_KEY, 1)
    if a.get("name") and a["name"][0].lower() != "fdenytsconnections":
        raise PSError(f"Property {a['name'][0]} does not exist at path {a['path']}.", "Get-ItemProperty", "InvalidArgument", "System.Management.Automation.PSArgumentException,Microsoft.PowerShell.Commands.GetItemPropertyCommand")
    m.record_evidence(ctx.win, "registry_read", key="fdenytsconnections")
    return [_obj("RegistryValue", fDenyTSConnections=val, PSPath=f"Microsoft.PowerShell.Core\\Registry::HKEY_LOCAL_MACHINE\\System\\CurrentControlSet\\Control\\Terminal Server",
                 PSChildName="Terminal Server", _cols=["fDenyTSConnections", "PSPath", "PSChildName"])]


@cmdlet("Set-ItemProperty", {"Path": "str", "Name": "str", "Value": "str", "Type": "str"}, ["Path", "Name", "Value"], mandatory=["Path", "Name"], mutating=True)
def _set_itemproperty(ctx, a):
    p = a["path"].rstrip("\\")
    if p.lower() != RDP_PATH or a["name"].lower() != "fdenytsconnections":
        raise PSError(f"Cannot find path '{a['path']}' because it does not exist. (This lab host models only the registry values its lab uses.)", "Set-ItemProperty", "ObjectNotFound",
                      "PathNotFound,Microsoft.PowerShell.Commands.SetItemPropertyCommand")
    try:
        v = int(a.get("value"))
    except (TypeError, ValueError):
        raise PSError("Cannot convert the value to type System.Int32.", "Set-ItemProperty", "InvalidArgument")
    if v not in (0, 1):
        raise PSError("fDenyTSConnections accepts only 0 or 1.", "Set-ItemProperty", "InvalidArgument")
    ctx.win["registry"][RDP_KEY] = v
    ctx.win.setdefault("registry_changes", []).append({"key": "fDenyTSConnections", "value": v})
    return []


VIEWS["RegistryValue"] = ("list", ["fDenyTSConnections", "PSPath", "PSChildName"])


# ═══════════════════════════ IIS ═══════════════════════════════════════════════

WEB = "WebAdministration"


def _iis(ctx: Ctx, cmd: str) -> dict:
    if m.host_name(ctx.win, ctx.host) != ctx.world["computer_name"] or "Web-Server" not in m.host_obj(ctx.win, ctx.host).get("roles", []):
        raise PSError(f"{cmd} : The Web Server (IIS) role is not installed on {ctx.host}.", cmd, "ObjectNotFound", "ModuleNotFound")
    return ctx.win["iis"]


def _bind_str(b: dict) -> str:
    return f"{b['ip']}:{b['port']}:{b['host']}"


@cmdlet("Get-Website", {"Name": "str"}, ["Name"])
def _get_website(ctx, a):
    iis = _iis(ctx, "Get-Website")
    m.record_evidence(ctx.win, "iis_query")
    out = []
    for s in iis["sites"]:
        if a.get("name") and s["name"].lower() != a["name"].lower():
            continue
        out.append(_obj("Site", Name=s["name"], ID=s["id"], State=s["state"], PhysicalPath=s["path"], Bindings=", ".join(f"{b['protocol']} {_bind_str(b)}" for b in s["bindings"]),
                        _cols=["Name", "ID", "State", "PhysicalPath", "Bindings"]))
    if a.get("name") and not out:
        raise PSError(f"Get-Website : Cannot find the site '{a['name']}'.", "Get-Website", "ObjectNotFound")
    return out


VIEWS["Site"] = ("table", ["Name", "ID", "State", "PhysicalPath", "Bindings"])


@cmdlet("Get-WebBinding", {"Name": "str", "Port": "int", "Protocol": "str", "HostHeader": "str"}, ["Name"])
def _get_webbinding(ctx, a):
    iis = _iis(ctx, "Get-WebBinding")
    out = []
    for s in iis["sites"]:
        if a.get("name") and s["name"].lower() != a["name"].lower():
            continue
        for b in s["bindings"]:
            out.append(_obj("WebBinding", protocol=b["protocol"], bindingInformation=_bind_str(b), sslFlags=0, Site=s["name"], _cols=["protocol", "bindingInformation", "sslFlags"]))
    m.record_evidence(ctx.win, "iis_bindings_query")
    return out


VIEWS["WebBinding"] = ("table", ["protocol", "bindingInformation", "sslFlags"])


def _need_site(ctx: Ctx, name: str, cmd: str) -> dict:
    s = m.iis_site(ctx.win, name)
    if not s:
        raise PSError(f"{cmd} : Cannot find the site '{name}'.", cmd, "ObjectNotFound")
    return s


@cmdlet("New-WebBinding", {"Name": "str", "Protocol": "str", "Port": "int", "IPAddress": "str", "HostHeader": "str"}, ["Name"], mandatory=["Name"], mutating=True)
def _new_webbinding(ctx, a):
    _iis(ctx, "New-WebBinding")
    s = _need_site(ctx, a["name"], "New-WebBinding")
    b = {"protocol": (a.get("protocol") or "http").lower(), "ip": a.get("ipaddress") or "*", "port": a.get("port") or 80, "host": a.get("hostheader") or ""}
    if any((x["protocol"], x["ip"], x["port"], x["host"].lower()) == (b["protocol"], b["ip"], b["port"], b["host"].lower()) for x in s["bindings"]):
        raise PSError("New-WebBinding : Filename: \nError: Cannot add duplicate collection entry of type 'binding' with combined key attributes 'protocol, bindingInformation' respectively set to "
                      f"'{b['protocol']}, {_bind_str(b)}'", "New-WebBinding", "NotSpecified", "System.Runtime.InteropServices.COMException")
    s["bindings"].append(b)
    return []


@cmdlet("Set-WebBinding", {"Name": "str", "BindingInformation": "str", "PropertyName": "str", "Value": "str"}, ["Name"], mandatory=["Name", "BindingInformation", "PropertyName", "Value"], mutating=True)
def _set_webbinding(ctx, a):
    _iis(ctx, "Set-WebBinding")
    s = _need_site(ctx, a["name"], "Set-WebBinding")
    b = next((x for x in s["bindings"] if _bind_str(x).lower() == a["bindinginformation"].lower()), None)
    if not b:
        raise PSError(f"Set-WebBinding : The binding '{a['bindinginformation']}' was not found on site '{a['name']}'.", "Set-WebBinding", "ObjectNotFound")
    prop = a["propertyname"].lower()
    if prop == "hostheader":
        b["host"] = a["value"]
    elif prop == "port":
        b["port"] = int(a["value"])
    elif prop == "ipaddress":
        b["ip"] = a["value"]
    else:
        raise PSError(f"Set-WebBinding : The property '{a['propertyname']}' is not supported here (HostHeader, Port, IPAddress).", "Set-WebBinding", "InvalidArgument")
    ctx.win.setdefault("iis_changes", []).append({"site": s["name"], "bindings": [dict(x) for x in s["bindings"]]})
    return []


@cmdlet("Remove-WebBinding", {"Name": "str", "BindingInformation": "str", "Protocol": "str", "Port": "int", "HostHeader": "str"}, ["Name"], mandatory=["Name"], mutating=True)
def _remove_webbinding(ctx, a):
    _iis(ctx, "Remove-WebBinding")
    s = _need_site(ctx, a["name"], "Remove-WebBinding")
    before = len(s["bindings"])
    s["bindings"] = [x for x in s["bindings"] if not ((a.get("bindinginformation") and _bind_str(x).lower() == a["bindinginformation"].lower())
                                                      or (a.get("port") and x["port"] == a["port"] and x["host"].lower() == (a.get("hostheader") or "").lower()))]
    if len(s["bindings"]) == before:
        raise PSError("Remove-WebBinding : The binding was not found.", "Remove-WebBinding", "ObjectNotFound")
    ctx.win.setdefault("iis_changes", []).append({"site": s["name"], "bindings": [dict(x) for x in s["bindings"]]})
    return []


@cmdlet("Start-Website", {"Name": "str"}, ["Name"], mandatory=["Name"], mutating=True)
def _start_website(ctx, a):
    iis = _iis(ctx, "Start-Website")
    s = _need_site(ctx, a["name"], "Start-Website")
    if s["state"] == "Started":
        return []
    other = m.iis_conflict(ctx.win, s)
    if other:
        raise PSError("Start-Website : Cannot create a file when that file already exists. (Exception from HRESULT: 0x800700B7)\n"
                      f"(The binding {_bind_str(s['bindings'][0])} is already in use by the started site '{other['name']}'.)", "Start-Website", "NotSpecified",
                      "System.Runtime.InteropServices.COMException,Microsoft.IIs.PowerShell.Provider.StartWebsiteCommand")
    s["state"] = "Started"
    return []


@cmdlet("Stop-Website", {"Name": "str"}, ["Name"], mandatory=["Name"], mutating=True)
def _stop_website(ctx, a):
    _iis(ctx, "Stop-Website")
    _need_site(ctx, a["name"], "Stop-Website")["state"] = "Stopped"
    ctx.win.setdefault("iis_stopped", []).append(a["name"])
    return []


@cmdlet("Get-WebAppPoolState", {"Name": "str"}, ["Name"], mandatory=["Name"])
def _get_poolstate(ctx, a):
    _iis(ctx, "Get-WebAppPoolState")
    p = m.iis_pool(ctx.win, a["name"])
    if not p:
        raise PSError(f"Get-WebAppPoolState : Cannot find the application pool '{a['name']}'.", "Get-WebAppPoolState", "ObjectNotFound")
    m.record_evidence(ctx.win, "iis_pool_query", name=a["name"].lower())
    return [_obj("WebAppPoolState", Value=p["state"], ItemXPath=f"/system.applicationHost/applicationPools/add[@name='{p['name']}']", _cols=["Value", "ItemXPath"])]


VIEWS["WebAppPoolState"] = ("table", ["Value", "ItemXPath"])


@cmdlet("Start-WebAppPool", {"Name": "str"}, ["Name"], mandatory=["Name"], mutating=True)
def _start_pool(ctx, a):
    _iis(ctx, "Start-WebAppPool")
    p = m.iis_pool(ctx.win, a["name"])
    if not p:
        raise PSError(f"Start-WebAppPool : Cannot find the application pool '{a['name']}'.", "Start-WebAppPool", "ObjectNotFound")
    p["state"] = "Started"
    return []


@cmdlet("Stop-WebAppPool", {"Name": "str"}, ["Name"], mandatory=["Name"], mutating=True)
def _stop_pool(ctx, a):
    _iis(ctx, "Stop-WebAppPool")
    p = m.iis_pool(ctx.win, a["name"])
    if not p:
        raise PSError(f"Stop-WebAppPool : Cannot find the application pool '{a['name']}'.", "Stop-WebAppPool", "ObjectNotFound")
    p["state"] = "Stopped"
    return []


@cmdlet("Invoke-WebRequest", {"Uri": "str", "UseBasicParsing": "sw", "TimeoutSec": "int", "Method": "str"}, ["Uri"], mandatory=["Uri"])
def _invoke_webrequest(ctx, a):
    status, body = m.http_get(ctx.world, a["uri"])
    m.record_evidence(ctx.win, "http_get", uri=a["uri"].lower(), status=status)
    if status == 0:
        raise PSError(f"Invoke-WebRequest : {body}", "Invoke-WebRequest", "InvalidOperation", "WebCmdletWebResponseException,Microsoft.PowerShell.Commands.InvokeWebRequestCommand")
    if status >= 400 or status == 503:
        raise PSError(f"Invoke-WebRequest : The remote server returned an error: ({status}) {'Server Unavailable' if status == 503 else 'Error'}.", "Invoke-WebRequest", "InvalidOperation",
                      "WebCmdletWebResponseException,Microsoft.PowerShell.Commands.InvokeWebRequestCommand")
    return [_obj("WebResponse", StatusCode=status, StatusDescription="OK", Content=body, RawContentLength=len(body), _cols=["StatusCode", "StatusDescription", "Content", "RawContentLength"])]


VIEWS["WebResponse"] = ("list", ["StatusCode", "StatusDescription", "Content", "RawContentLength"])


# ═══════════════════════════ scheduled tasks ════════════════════════════════════

def _tasks(ctx: Ctx) -> list[dict]:
    return m.host_obj(ctx.win, ctx.host)["tasks"]


def _task_obj(t: dict) -> dict:
    return _obj("ScheduledTask", TaskPath="\\", TaskName=t["name"], State=t["state"], Author=t.get("author", ""), Description=t.get("desc", ""),
                Principal={"UserId": t.get("run_as", "SYSTEM"), "LogonType": "Password" if t.get("run_as", "").lower().startswith("corp") else "ServiceAccount", "RunLevel": "Limited"},
                _cols=["TaskPath", "TaskName", "State"])


VIEWS["ScheduledTask"] = ("table", ["TaskPath", "TaskName", "State"])


@cmdlet("Get-ScheduledTask", {"TaskName": "str", "TaskPath": "str"}, ["TaskName"])
def _get_task(ctx, a):
    out = [t for t in _tasks(ctx) if not a.get("taskname") or fnmatch.fnmatch(t["name"].lower(), a["taskname"].lower())]
    if a.get("taskname") and not out and "*" not in a["taskname"]:
        raise PSError(f"No MSFT_ScheduledTask objects found with property 'TaskName' equal to '{a['taskname']}'.  Verify the value of the property and retry.", "Get-ScheduledTask",
                      "ObjectNotFound", "CmdletizationQuery_NotFound_TaskName,Get-ScheduledTask")
    m.record_evidence(ctx.win, "task_query", host=ctx.host)
    return [_task_obj(t) for t in out]


@cmdlet("Get-ScheduledTaskInfo", {"TaskName": "str"}, ["TaskName"], mandatory=["TaskName"])
def _get_taskinfo(ctx, a):
    t = next((x for x in _tasks(ctx) if x["name"].lower() == a["taskname"].lower()), None)
    if not t:
        raise PSError(f"No MSFT_ScheduledTask objects found with property 'TaskName' equal to '{a['taskname']}'.", "Get-ScheduledTaskInfo", "ObjectNotFound", "CmdletizationQuery_NotFound_TaskName,Get-ScheduledTaskInfo")
    m.record_evidence(ctx.win, "task_query", host=ctx.host)
    return [_obj("ScheduledTaskInfo", LastRunTime=PSDate(ctx.win["clock"] - 300), LastTaskResult=2147943726 if t.get("stale_password") else 0, NextRunTime=PSDate(ctx.win["clock"] + 300),
                 NumberOfMissedRuns=0, TaskName=t["name"], _cols=["LastRunTime", "LastTaskResult", "NextRunTime", "NumberOfMissedRuns", "TaskName"])]


VIEWS["ScheduledTaskInfo"] = ("list", ["LastRunTime", "LastTaskResult", "NextRunTime", "NumberOfMissedRuns", "TaskName"])


def _task_target(ctx: Ctx, a: dict, cmd: str) -> dict:
    t = next((x for x in _tasks(ctx) if x["name"].lower() == (a.get("taskname") or "").lower()), None)
    if not t:
        raise PSError(f"No MSFT_ScheduledTask objects found with property 'TaskName' equal to '{a.get('taskname')}'.", cmd, "ObjectNotFound", f"CmdletizationQuery_NotFound_TaskName,{cmd}")
    return t


@cmdlet("Disable-ScheduledTask", {"TaskName": "str", "TaskPath": "str"}, ["TaskName"], mandatory=["TaskName"], mutating=True)
def _disable_task(ctx, a):
    t = _task_target(ctx, a, "Disable-ScheduledTask")
    t["state"] = "Disabled"
    ctx.win.setdefault("task_changes", []).append({"host": ctx.host, "task": t["name"], "state": "Disabled"})
    return [_task_obj(t)]


@cmdlet("Stop-ScheduledTask", {"TaskName": "str", "TaskPath": "str"}, ["TaskName"], mandatory=["TaskName"], mutating=True)
def _stop_task(ctx, a):
    _task_target(ctx, a, "Stop-ScheduledTask")
    return []


@cmdlet("Unregister-ScheduledTask", {"TaskName": "str", "TaskPath": "str", "Confirm": "bool"}, ["TaskName"], mandatory=["TaskName"], mutating=True)
def _unregister_task(ctx, a):
    t = _task_target(ctx, a, "Unregister-ScheduledTask")
    if a.get("confirm", True) is not False:
        raise PSError("Unregister-ScheduledTask : confirmation required; re-run with -Confirm:$false.", "Unregister-ScheduledTask", "OperationStopped")
    _tasks(ctx).remove(t)
    ctx.win.setdefault("task_changes", []).append({"host": ctx.host, "task": t["name"], "state": "Removed"})
    return []


# ═══════════════════════════ Windows Update (PSWindowsUpdate) ═══════════════════

@cmdlet("Get-WUHistory", {"Last": "int"}, [], module="")
def _get_wuhistory(ctx, a):
    m.record_evidence(ctx.win, "wu_history")
    out = []
    for u in ctx.world.get("updates", []):
        res = "Succeeded" if u["status"] == "installed" else ("Failed" if u["status"] == "failed" else "Pending")
        out.append(_obj("WUHistory", ComputerName=ctx.host, Operation="Installation", Result=res, KB=u["kb"], Title=u["title"] + (f" ({u['error_code']})" if u.get("error_code") else ""),
                        Date=PSDate(ctx.win["clock"] - 3600)))
    return out


VIEWS["WUHistory"] = ("table", ["ComputerName", "Operation", "Result", "KB", "Title", "Date"])


@cmdlet("Install-WindowsUpdate", {"KBArticleID": "list", "AcceptAll": "sw", "IgnoreReboot": "sw", "AutoReboot": "sw", "Install": "sw", "MicrosoftUpdate": "sw"}, ["KBArticleID"],
        mutating=True)
def _install_wu(ctx, a):
    if not a.get("acceptall"):
        raise PSError("Install-WindowsUpdate : confirmation required; add -AcceptAll (this console cannot answer prompts).", "Install-WindowsUpdate", "OperationStopped")
    kbs = a.get("kbarticleid") or [u["kb"] for u in ctx.world.get("updates", []) if u["status"] != "installed"]
    ups = []
    for kb in kbs:
        u = next((x for x in ctx.world.get("updates", []) if x["kb"].lower() == kb.lower()), None)
        if not u:
            raise PSError(f"Install-WindowsUpdate : No update '{kb}' is offered to this computer.", "Install-WindowsUpdate", "ObjectNotFound")
        ups.append(u)
    wu = m.find_service(ctx.world, ctx.host, "wuauserv")
    if wu is None or wu["startup"] == "disabled":
        raise PSError("Install-WindowsUpdate : The Windows Update service is disabled and cannot install updates.", "Install-WindowsUpdate", "InvalidOperation", "ServiceDisabled")
    out = []
    for u in ups:
        if u["status"] == "installed":
            out.append(_obj("WUInstall", Result="Installed", KB=u["kb"], Size="", Title=u["title"], _cols=["Result", "KB", "Title"]))
            continue
        if ctx.win["dism"].get("store_corrupt"):
            u["status"], u["error_code"] = "failed", "0x80073712"
            m.add_event(ctx.win, ctx.host, "System", 20, "Error", "Microsoft-Windows-WindowsUpdateClient",
                        f"Installation Failure: Windows failed to install the following update with error 0x80073712: {u['title']}.")
            out.append(_obj("WUInstall", Result="Failed", KB=u["kb"], Size="", Title=u["title"] + " (0x80073712)", _cols=["Result", "KB", "Title"]))
            continue
        u["status"], u["error_code"] = "installed", ""
        u["installed_at"] = ctx.win["clock"]
        m.add_event(ctx.win, ctx.host, "System", 19, "Information", "Microsoft-Windows-WindowsUpdateClient",
                    f"Installation Successful: Windows successfully installed the following update: {u['title']}")
        if u.get("requires_reboot"):
            from . import windows_sys as _ws
            u["pending_reboot"] = True
            _ws.set_pending_reboot(m.host_obj(ctx.win, ctx.host), "cbs", "wu")
        out.append(_obj("WUInstall", Result="Installed", KB=u["kb"], Size="", Title=u["title"], _cols=["Result", "KB", "Title"]))
    if a.get("autoreboot") and any(u.get("pending_reboot") for u in ups):
        from . import windows_boot as _wb
        _wb.reboot_host(ctx.world, ctx.host, reason="Operating System: Recovery (Planned)")
        ctx.win["ui_event"] = {"type": "reboot", "host": ctx.host}
    return out


VIEWS["WUInstall"] = ("table", ["Result", "KB", "Title"])
