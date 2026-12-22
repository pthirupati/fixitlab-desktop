"""Host-level state of the graded Windows model that is neither Active Directory nor a role: the registry, local accounts and groups,
disks and partitions, certificates, listeners, and the pending-reboot markers. Pure data + rules; cmdlets live in `windows_ps_sys.py`.
"""

from __future__ import annotations

import re

from . import windows_model as m

HIVES = {"hklm": "HKLM:", "hkey_local_machine": "HKLM:", "hkcu": "HKCU:", "hkey_current_user": "HKCU:", "hkcr": "HKCR:", "hkey_classes_root": "HKCR:", "hku": "HKU:"}


# ── registry ────────────────────────────────────────────────────────────────────

def norm_key(path: str) -> str:
    p = (path or "").strip().replace("/", "\\")
    p = re.sub(r"^(Microsoft\.PowerShell\.Core\\)?Registry::", "", p, flags=re.I)
    hive, _, rest = p.partition("\\")
    h = HIVES.get(hive.lower().rstrip(":"))
    if not h:
        return ""
    return (h + ("\\" + rest.strip("\\") if rest.strip("\\") else "")).rstrip("\\")


def is_reg_path(path: str) -> bool:
    return bool(norm_key(path))


def _reg(h: dict) -> dict:
    return h.setdefault("reg", {})


def reg_key(h: dict, path: str, create: bool = False) -> dict | None:
    k = norm_key(path)
    store = _reg(h)
    if k.lower() in store:
        return store[k.lower()]
    if create and k:
        store[k.lower()] = {"path": k, "values": {}}
        parts = k.split("\\")
        for i in range(1, len(parts)):
            sub = "\\".join(parts[:i])
            store.setdefault(sub.lower(), {"path": sub, "values": {}})
        return store[k.lower()]
    return None


def reg_exists(win: dict, host: str, path: str) -> bool:
    h = m.host_obj(win, host)
    k = norm_key(path)
    if not h or not k:
        return False
    if reg_key(h, k) is not None:
        return True
    if any(x.startswith(k.lower() + "\\") for x in _reg(h)):
        return True
    return pending_marker_key(h, k)


def reg_set(win: dict, host: str, path: str, name: str, value, typ: str = "") -> None:
    h = m.host_obj(win, host)
    key = reg_key(h, path, create=True)
    typ = typ or ("DWord" if isinstance(value, int) and not isinstance(value, bool) else "String")
    key["values"][name.lower()] = {"name": name, "value": value, "type": typ}
    full = key["path"] + "\\" + name
    for lk in list(win.get("registry", {})):
        if lk.lower() == full.lower():
            win["registry"][lk] = value


def reg_get(win: dict, host: str, path: str, name: str):
    h = m.host_obj(win, host)
    key = reg_key(h, path)
    if key and name.lower() in key["values"]:
        return key["values"][name.lower()]["value"]
    k = norm_key(path)
    for lk, v in win.get("registry", {}).items():
        if lk.lower() == (k + "\\" + name).lower():
            return v
    return None


def reg_has(win: dict, host: str, path: str, name: str) -> bool:
    h = m.host_obj(win, host)
    key = reg_key(h, path)
    if key and name.lower() in key["values"]:
        return True
    k = norm_key(path)
    return any(lk.lower() == (k + "\\" + name).lower() for lk in win.get("registry", {}))


def reg_delete_value(win: dict, host: str, path: str, name: str) -> bool:
    h = m.host_obj(win, host)
    key = reg_key(h, path)
    if key and name.lower() in key["values"]:
        del key["values"][name.lower()]
        return True
    return False


def reg_delete_key(win: dict, host: str, path: str) -> int:
    h = m.host_obj(win, host)
    k = norm_key(path).lower()
    n = 0
    for x in list(_reg(h)):
        if x == k or x.startswith(k + "\\"):
            del _reg(h)[x]
            n += 1
    return n


def reg_rename_key(win: dict, host: str, path: str, new_name: str) -> bool:
    h = m.host_obj(win, host)
    k = norm_key(path)
    parent, _, _leaf = k.rpartition("\\")
    new = parent + "\\" + new_name
    moved = False
    for x in list(_reg(h)):
        if x == k.lower() or x.startswith(k.lower() + "\\"):
            ent = _reg(h).pop(x)
            ent["path"] = new + ent["path"][len(k):]
            _reg(h)[ent["path"].lower()] = ent
            moved = True
    return moved


def reg_subkeys(win: dict, host: str, path: str) -> list[str]:
    h = m.host_obj(win, host)
    k = norm_key(path)
    out = {}
    for x, ent in _reg(h).items():
        if x.startswith(k.lower() + "\\"):
            first = ent["path"][len(k) + 1:].split("\\", 1)[0]
            out[first.lower()] = first
    if k.lower().endswith("\\component based servicing") and "RebootPending" not in out.values() and pending_marker_key(h, k + "\\RebootPending"):
        out["rebootpending"] = "RebootPending"
    return sorted(out.values(), key=str.lower)


PENDING_KEYS = {
    "hklm:\\software\\microsoft\\windows\\currentversion\\component based servicing\\rebootpending": "cbs",
    "hklm:\\software\\microsoft\\windows\\currentversion\\windowsupdate\\auto update\\rebootrequired": "wu",
}


def pending_marker_key(h: dict, k: str) -> bool:
    kind = PENDING_KEYS.get(k.lower())
    return bool(kind and kind in (h.get("pending_reboot") or []))


def pending_reboot(h: dict) -> list[str]:
    return list(h.get("pending_reboot") or [])


def set_pending_reboot(h: dict, *kinds: str) -> None:
    cur = list(h.get("pending_reboot") or [])
    for k in kinds:
        if k not in cur:
            cur.append(k)
    h["pending_reboot"] = cur


# ── local accounts ──────────────────────────────────────────────────────────────

def local_accounts(win: dict, host: str) -> dict:
    h = m.host_obj(win, host)
    la = h.get("local")
    if la is None:
        la = {"users": {
            "Administrator": {"name": "Administrator", "enabled": True, "desc": "Built-in account for administering the computer/domain", "pwd_last_set": win["clock"] - 60 * m.DAY},
            "DefaultAccount": {"name": "DefaultAccount", "enabled": False, "desc": "A user account managed by the system.", "pwd_last_set": 0},
            "Guest": {"name": "Guest", "enabled": False, "desc": "Built-in account for guest access to the computer/domain", "pwd_last_set": 0},
            "WDAGUtilityAccount": {"name": "WDAGUtilityAccount", "enabled": False, "desc": "A user account managed and used by the system for Windows Defender Application Guard scenarios.", "pwd_last_set": win["clock"] - 90 * m.DAY},
        }, "groups": {
            "Administrators": {"desc": "Administrators have complete and unrestricted access to the computer/domain",
                               "members": [f"{h_name(win, h)}\\Administrator", f"{m.NETBIOS}\\Domain Admins"]},
            "Users": {"desc": "Users are prevented from making accidental or intentional system-wide changes and can run most applications",
                      "members": ["NT AUTHORITY\\INTERACTIVE", "NT AUTHORITY\\Authenticated Users", f"{m.NETBIOS}\\Domain Users"]},
            "Remote Desktop Users": {"desc": "Members in this group are granted the right to logon remotely", "members": []},
            "Remote Management Users": {"desc": "Members of this group can access WMI resources over management protocols (such as WS-Management via the Windows Remote Management service).", "members": []},
            "Backup Operators": {"desc": "Backup Operators can override security restrictions for the sole purpose of backing up or restoring files", "members": []},
            "Event Log Readers": {"desc": "Members of this group can read event logs from local machine", "members": []},
            "Performance Monitor Users": {"desc": "Members of this group can access performance counter data locally and remotely", "members": []},
            "Guests": {"desc": "Guests have the same access as members of the Users group by default, except for the Guest account which is further restricted", "members": [f"{h_name(win, h)}\\Guest"]},
        }}
        h["local"] = la
    return la


def h_name(win: dict, h: dict) -> str:
    for k, v in win["hosts"].items():
        if v is h:
            return k
    return "HOST"


def principal_key(p: str, host: str) -> str:
    p = (p or "").strip()
    if "\\" not in p and "@" not in p:
        return f"{host}\\{p}".lower()
    if "@" in p:
        u, _, d = p.partition("@")
        return f"{m.NETBIOS}\\{u}".lower()
    return p.lower()


def resolve_principal(world: dict, host: str, p: str) -> tuple[str, str] | None:
    """-> (canonical 'DOMAIN\\name', kind) or None when the account does not exist. Domain accounts are looked up in AD."""
    win = world["win"]
    p = (p or "").strip()
    la = local_accounts(win, host)
    if "\\" not in p and "@" not in p:
        for n in la["users"]:
            if n.lower() == p.lower():
                return f"{host}\\{n}", "user"
        for g in la["groups"]:
            if g.lower() == p.lower():
                return f"{host}\\{g}", "group"
        return None
    dom, _, name = p.partition("\\") if "\\" in p else (m.NETBIOS, "", p.split("@")[0])
    if dom.lower() in (host.lower(),):
        return resolve_principal(world, host, name)
    if dom.lower() in (m.NETBIOS.lower(), m.DOMAIN.lower()):
        u = m.find_user(world, name)
        if u:
            return f"{m.NETBIOS}\\{u['name']}", "user"
        for g in world["ad"].get("groups", []):
            if g["name"].lower() == name.lower():
                return f"{m.NETBIOS}\\{g['name']}", "group"
        if name.endswith("$") and (m.host_name(win, name[:-1]) or ""):
            return f"{m.NETBIOS}\\{name}", "computer"
    return None


def in_local_group(world: dict, host: str, group: str, sam: str) -> bool:
    """Is domain user `sam` effectively a member of local `group` on `host` (directly or through a domain group)?"""
    win = world["win"]
    la = local_accounts(win, host)
    grp = next((v for k, v in la["groups"].items() if k.lower() == group.lower()), None)
    if grp is None:
        return False
    groups = m.user_groups(world, sam) | {"domain users"}
    for mem in grp["members"]:
        dom, _, nm = mem.partition("\\")
        if dom.upper() == m.NETBIOS and (nm.lower() == sam.lower() or nm.lower() in groups):
            return True
        if dom.upper() == "NT AUTHORITY" and nm.lower() == "authenticated users":
            return True
    return False


# ── disks ───────────────────────────────────────────────────────────────────────

def disks(h: dict) -> list[dict]:
    return h.setdefault("disks", [])


# ── certificates ────────────────────────────────────────────────────────────────

def certs(h: dict, store: str = "My") -> list[dict]:
    return h.setdefault("certs", {}).setdefault(store, [])


def cert_expired(win: dict, c: dict) -> bool:
    return win["clock"] > c["not_after"]


def cert_thumb(seed: str) -> str:
    import hashlib
    return hashlib.sha1(seed.encode()).hexdigest().upper()
