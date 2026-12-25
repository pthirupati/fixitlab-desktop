"""Host-role cmdlets for the graded Windows console: disks and partitions, certificates and IIS TLS bindings, Hyper-V, printing, BitLocker,
Microsoft Defender, the network profile / DNS client, and PSWindowsUpdate-adjacent helpers.

Each family is a small state machine over the host dict with the rule Windows applies (a partition can only grow into adjacent free space,
a certificate is trusted only if it is in date, names the host and has a private key, a stuck print job is released only when the spooler lets go
of its file...). Output layouts are simplified; names and parameters follow Microsoft Learn.
"""

from __future__ import annotations

import fnmatch
import re

from . import windows_boot as wb
from . import windows_model as m
from . import windows_sys as ws
from .windows_ps import CMDLETS, EXTERNALS, FORMATTER_FN, PSDateTime, PSError, VIEWS, Ctx, _prop, cmdlet, external, text
from .windows_ps_cmds import SERVICE_START_HOOKS, SERVICE_STOP_HOOKS, PSSize, _host, _obj, _items
from .windows_ps_script import to_str, unwrap
from . import windows_ps_ops  # noqa: F401  (registers earlier cmdlets this module extends)

GB = 1 << 30


def _size(v) -> int:
    v = unwrap(v)
    if isinstance(v, (int, float)):
        return int(v)
    mm = re.fullmatch(r"\s*([\d.]+)\s*(KB|MB|GB|TB)?\s*", str(v), re.I)
    if not mm:
        raise PSError(f"Cannot convert value \"{v}\" to type \"System.UInt64\". Error: \"Input string was not in a correct format.\"", "", "InvalidArgument")
    return int(float(mm.group(1)) * {"": 1, "KB": 1 << 10, "MB": 1 << 20, "GB": 1 << 30, "TB": 1 << 40}[(mm.group(2) or "").upper()])


# ═════ disks and partitions ══════════════════════════════════════════════════════

def _disks(ctx: Ctx, host: str | None = None) -> list[dict]:
    return ws.disks(m.host_obj(ctx.win, host or ctx.host))


def _vol(h: dict, letter: str) -> dict | None:
    return next((v for v in h.get("volumes", []) if v["letter"][0].upper() == letter[0].upper()), None)


def _part_obj(d: dict, p: dict, off: int) -> dict:
    return _obj("Partition", DiskNumber=d["number"], PartitionNumber=p["n"], DriveLetter=p.get("letter", ""), Offset=off, Size=PSSize(int(p["size_gb"] * GB)), Type=p.get("type", "Basic"),
                _cols=["PartitionNumber", "DriveLetter", "Offset", "Size", "Type"])


VIEWS["Partition"] = ("table", ["PartitionNumber", "DriveLetter", "Offset", "Size", "Type"])


@cmdlet("Get-Disk", {"Number": "int"}, ["Number"])
def _get_disk(ctx, a):
    m.record_evidence(ctx.win, "disk_query", host=ctx.host)
    out = []
    for d in _disks(ctx):
        if a.get("number") is not None and d["number"] != a["number"]:
            continue
        out.append(_obj("Disk", Number=d["number"], FriendlyName=d.get("model", "VMware Virtual disk"), SerialNumber=f"6000C29{d['number']:04d}", HealthStatus="Healthy", OperationalStatus=d.get("status", "Online"),
                        TotalSize=PSSize(int(d["size_gb"] * GB)), PartitionStyle=d.get("style", "GPT"), _cols=["Number", "FriendlyName", "SerialNumber", "HealthStatus", "OperationalStatus", "TotalSize", "PartitionStyle"]))
    if a.get("number") is not None and not out:
        raise PSError(f"Get-Disk : No MSFT_Disk objects found with property 'Number' equal to '{a['number']}'.", "Get-Disk", "ObjectNotFound", "CmdletizationQuery_NotFound_Number,Get-Disk")
    return out


VIEWS["Disk"] = ("table", ["Number", "FriendlyName", "SerialNumber", "HealthStatus", "OperationalStatus", "TotalSize", "PartitionStyle"])


@cmdlet("Get-Partition", {"DriveLetter": "str", "DiskNumber": "int", "PartitionNumber": "int"}, ["DriveLetter"])
def _get_partition(ctx, a):
    m.record_evidence(ctx.win, "disk_query", host=ctx.host)
    out = []
    for d in _disks(ctx):
        if a.get("disknumber") is not None and d["number"] != a["disknumber"]:
            continue
        off = 1 << 20
        for p in d.get("parts", []):
            if (not a.get("driveletter") or p.get("letter", "").upper() == a["driveletter"][0].upper()) and (a.get("partitionnumber") is None or p["n"] == a["partitionnumber"]):
                out.append(_part_obj(d, p, off))
            off += int(p["size_gb"] * GB)
    if a.get("driveletter") and not out:
        raise PSError(f"Get-Partition : No matching MSFT_Partition objects found by CIM query for instances of the ROOT/Microsoft/Windows/Storage/MSFT_Partition class on the CIM server: "
                      f"SELECT * FROM MSFT_Partition  WHERE ((DriveLetter = '{a['driveletter'][0]}')).  Verify query parameters and retry.", "Get-Partition", "ObjectNotFound", "CmdletizationQuery_NotFound")
    return out


def _find_part(ctx: Ctx, letter: str, cmd: str) -> tuple[dict, dict, int]:
    for d in _disks(ctx):
        for i, p in enumerate(d.get("parts", [])):
            if p.get("letter", "").upper() == letter[0].upper():
                return d, p, i
    raise PSError(f"{cmd} : No matching MSFT_Partition objects found by CIM query for instances of the ROOT/Microsoft/Windows/Storage/MSFT_Partition class on the CIM server.  Verify query parameters and retry.",
                  cmd, "ObjectNotFound", "CmdletizationQuery_NotFound")


def _supported(ctx: Ctx, d: dict, p: dict, i: int) -> tuple[float, float]:
    h = m.host_obj(ctx.win, ctx.host)
    v = _vol(h, p.get("letter") or "?") if p.get("letter") else None
    used = (v["size_gb"] - m.volume_free_gb(h, v["letter"])) if v else 0.1
    nxt_free = 0.0
    if i + 1 < len(d["parts"]) and d["parts"][i + 1].get("type") == "Unallocated":
        nxt_free = d["parts"][i + 1]["size_gb"]
    elif i + 1 == len(d["parts"]):
        nxt_free = max(0.0, d["size_gb"] - sum(x["size_gb"] for x in d["parts"]) - 0.01)
    return max(used, 0.1), p["size_gb"] + nxt_free


@cmdlet("Get-PartitionSupportedSize", {"DriveLetter": "str", "DiskNumber": "int", "PartitionNumber": "int"}, ["DriveLetter"])
def _get_supported(ctx, a):
    d, p, i = _find_part(ctx, a.get("driveletter") or "?", "Get-PartitionSupportedSize")
    lo, hi = _supported(ctx, d, p, i)
    m.record_evidence(ctx.win, "disk_query", host=ctx.host)
    return [_obj("PartitionSupportedSize", SizeMin=int(lo * GB), SizeMax=int(hi * GB), _cols=["SizeMin", "SizeMax"])]


VIEWS["PartitionSupportedSize"] = ("table", ["SizeMin", "SizeMax"])


@cmdlet("Resize-Partition", {"DriveLetter": "str", "Size": "str", "DiskNumber": "int", "PartitionNumber": "int"}, ["DriveLetter", "Size"], mandatory=["DriveLetter", "Size"], mutating=True)
def _resize_partition(ctx, a):
    d, p, i = _find_part(ctx, a["driveletter"], "Resize-Partition")
    want = _size(a["size"]) / GB
    lo, hi = _supported(ctx, d, p, i)
    if want < lo - 0.001 or want > hi + 0.001:
        raise PSError("Resize-Partition : Size Not Supported", "Resize-Partition", "InvalidArgument", "StorageWMI 4,Resize-Partition")
    delta = want - p["size_gb"]
    parts = d["parts"]
    if i + 1 < len(parts) and parts[i + 1].get("type") == "Unallocated":
        parts[i + 1]["size_gb"] = round(parts[i + 1]["size_gb"] - delta, 3)
        if parts[i + 1]["size_gb"] <= 0.01:
            parts.pop(i + 1)
    p["size_gb"] = round(want, 3)
    h = m.host_obj(ctx.win, ctx.host)
    v = _vol(h, p["letter"])
    if v:
        v["size_gb"] = round(want - 0.1, 2)
    ctx.win.setdefault("disk_changes", []).append({"host": ctx.host, "letter": p["letter"], "size_gb": p["size_gb"]})
    return []


@cmdlet("Format-Volume", {"DriveLetter": "str", "FileSystem": "str", "Confirm": "bool", "Force": "sw", "NewFileSystemLabel": "str"}, ["DriveLetter"], mandatory=["DriveLetter"], mutating=True)
def _format_volume(ctx, a):
    h = m.host_obj(ctx.win, ctx.host)
    letter = a["driveletter"][0].upper()
    v = _vol(h, letter)
    if not v:
        raise PSError(f"Format-Volume : No MSFT_Volume objects found with property 'DriveLetter' equal to '{letter}'.", "Format-Volume", "ObjectNotFound")
    if letter == "C":
        raise PSError("Format-Volume : The volume cannot be formatted because it contains the running operating system.", "Format-Volume", "InvalidOperation")
    n = 0
    for k in list(h["fs"]):
        if k[:2].upper() == letter + ":" and len(k) > 3:
            del h["fs"][k]
            n += 1
    v["base_used_gb"] = 0
    ctx.win.setdefault("damage", []).append(f"formatted {letter}: ({n} items lost)")
    return []


# ═════ certificates and IIS TLS binding ══════════════════════════════════════════

def _cert_by_thumb(h: dict, thumb: str, store: str = "My") -> dict | None:
    return next((c for c in ws.certs(h, store) if c["thumbprint"].lower() == (thumb or "").lower()), None)


def _cert_obj(c, win):
    from .windows_ps_sys import _cert_obj as co
    return co(c, win)


def cert_trust_problem(win: dict, h: dict, c: dict | None, host: str) -> str:
    """'' if a TLS client would trust `c` for `host`; else the problem."""
    if c is None:
        return "no certificate is bound"
    if win["clock"] > c["not_after"]:
        return "the certificate has expired"
    if win["clock"] < c["not_before"]:
        return "the certificate is not valid yet"
    names = [n.lower() for n in c.get("san", [])] or [c["subject"].lower().replace("cn=", "")]
    if not any(fnmatch.fnmatch(host.lower(), n) for n in names):
        return f"the certificate names {', '.join(names)} but not {host}"
    if c.get("issuer", c["subject"]) == c["subject"] and not _cert_by_thumb(h, c["thumbprint"], "Root"):
        return "the certificate is self-signed and not trusted"
    if "Server Authentication" not in c.get("eku", ["Server Authentication"]):
        return "the certificate is not valid for server authentication"
    if not c.get("has_key", True):
        return "the certificate has no private key"
    return ""


_orig_http_get = m.http_get


def _http_get2(world: dict, url: str):
    if not url.lower().startswith("https"):
        return _orig_http_get(world, url)
    win = world["win"]
    rest = url.split("://", 1)[-1]
    hostport, _, _path = rest.partition("/")
    host, _, port = hostport.partition(":")
    port = int(port or 443)
    ans, _ = m.dns_resolve(win, host) if not host.replace(".", "").isdigit() else ([{"type": "A", "data": host}], False)
    ips = [x["data"] for x in ans if x["type"] == "A"]
    h = win["hosts"][world["computer_name"]]
    if not ips:
        return 0, "The remote name could not be resolved: '%s'" % host
    if ips[0] != h["ip"]:
        return 200, "(not modelled)"
    best = None
    for s in win["iis"]["sites"]:
        if s["state"] != "Started":
            continue
        for b in s["bindings"]:
            if b["protocol"] == "https" and b["port"] == port and (b["host"] == "" or b["host"].lower() == host.lower()):
                if best is None or (b["host"] and not best[1]["host"]):
                    best = (s, b)
    if not best:
        return 0, "Unable to connect to the remote server"
    s, b = best
    problem = cert_trust_problem(win, h, _cert_by_thumb(h, b.get("cert", ""), b.get("cert_store", "My")), host)
    if problem:
        return 0, f"The underlying connection was closed: Could not establish trust relationship for the SSL/TLS secure channel. ({problem})"
    pool = m.iis_pool(win, s.get("pool", ""))
    if pool and pool["state"] != "Started":
        return 503, "Service Unavailable"
    return 200, s.get("content", s["name"])


m.http_get = _http_get2


def _bind_str(b: dict) -> str:
    return f"{b['ip']}:{b['port']}:{b['host']}"


@cmdlet("Get-WebBinding", {"Name": "str", "Port": "int", "Protocol": "str", "HostHeader": "str"}, ["Name"])
def _get_webbinding2(ctx, a):
    from .windows_ps_roles import _iis
    iis = _iis(ctx, "Get-WebBinding")
    out = []
    for s in iis["sites"]:
        if a.get("name") and s["name"].lower() != a["name"].lower():
            continue
        for b in s["bindings"]:
            if a.get("protocol") and b["protocol"] != a["protocol"].lower():
                continue
            if a.get("port") and b["port"] != a["port"]:
                continue
            out.append(_obj("WebBinding", protocol=b["protocol"], bindingInformation=_bind_str(b), sslFlags=b.get("ssl_flags", 0), certificateHash=b.get("cert", ""),
                            certificateStoreName=b.get("cert_store", "") if b.get("cert") else "", Site=s["name"], _cols=["protocol", "bindingInformation", "sslFlags"]))
    m.record_evidence(ctx.win, "iis_bindings_query")
    return out


from .windows_ps_script import METHOD_HOOKS  # noqa: E402


def _webbinding_method(ctx: Ctx, obj: dict, name: str, args: list):
    if name.lower() == "addsslcertificate":
        if len(args) < 2:
            raise PSError("Exception calling \"AddSslCertificate\" with \"2\" argument(s): the thumbprint and the store name are required.", "", "InvalidOperation", "MethodException")
        thumb, store = str(args[0]), str(args[1])
        h = m.host_obj(ctx.win, ctx.host)
        cert = _cert_by_thumb(h, thumb, {"my": "My"}.get(store.lower(), store))
        if cert is None:
            raise PSError(f"Exception calling \"AddSslCertificate\" with \"2\" argument(s): \"A certificate with thumbprint {thumb} was not found in the {store} store.\"", "", "InvalidOperation", "MethodException")
        site = m.iis_site(ctx.win, obj["Site"])
        b = next((x for x in site["bindings"] if _bind_str(x) == obj["bindingInformation"] and x["protocol"] == obj["protocol"]), None)
        if b is None or b["protocol"] != "https":
            raise PSError("Exception calling \"AddSslCertificate\": the binding is not an https binding.", "", "InvalidOperation", "MethodException")
        b["cert"], b["cert_store"] = cert["thumbprint"], "My"
        ctx.mutated = True
        ctx.win.setdefault("iis_changes", []).append({"site": site["name"], "cert": cert["thumbprint"]})
        return True, None
    return False, None


METHOD_HOOKS["WebBinding"] = _webbinding_method


@cmdlet("Get-Item", {"Path": "str", "LiteralPath": "str"}, ["Path"], mandatory=["Path"])
def _get_item(ctx, a):
    p = a["path"]
    mm = re.match(r"^cert:\\(localmachine|currentuser)\\(\w+)\\([0-9A-Fa-f]{40})$", p, re.I)
    if mm:
        h = m.host_obj(ctx.win, ctx.host)
        store = {"my": "My", "root": "Root", "ca": "CA", "trustedpeople": "TrustedPeople"}.get(mm.group(2).lower(), mm.group(2))
        c = _cert_by_thumb(h, mm.group(3), store)
        if c is None:
            raise PSError(f"Cannot find path '{p}' because it does not exist.", "Get-Item", "ObjectNotFound", "PathNotFound,Microsoft.PowerShell.Commands.GetItemCommand")
        return [_cert_obj(c, ctx.win)]
    if ws.is_reg_path(p):
        from .windows_ps_sys import _get_itemproperty2
        return _get_itemproperty2(ctx, {"path": [p]})
    from .windows_ps_cmds import _abs, _fs, _file_obj
    ap = _abs(ctx, p)
    f = next(((k, v) for k, v in _fs(ctx).items() if k.lower() == ap.lower().rstrip("\\")), None)
    if not f:
        raise PSError(f"Cannot find path '{ap}' because it does not exist.", "Get-Item", "ObjectNotFound", "PathNotFound,Microsoft.PowerShell.Commands.GetItemCommand")
    return [_file_obj(f[0], f[1])]


@cmdlet("Import-PfxCertificate", {"FilePath": "str", "CertStoreLocation": "str", "Password": "any", "Exportable": "sw"}, ["FilePath"], mandatory=["FilePath", "CertStoreLocation"], mutating=True)
def _import_pfx(ctx, a):
    from .windows_ps_cmds import _abs, _fs
    p = _abs(ctx, a["filepath"])
    f = next((v for k, v in _fs(ctx).items() if k.lower() == p.lower()), None)
    if f is None or not f.get("pfx"):
        raise PSError(f"Import-PfxCertificate : Cannot find path '{p}' (or it is not a PFX file).", "Import-PfxCertificate", "ObjectNotFound")
    if f.get("pfx_password") and unwrap(a.get("password")) not in (f["pfx_password"], {"_t": "SecureString", "value": f["pfx_password"]}) and (
            not isinstance(unwrap(a.get("password")), dict) or unwrap(a.get("password")).get("value") != f["pfx_password"]):
        raise PSError("Import-PfxCertificate : The specified network password is not correct.", "Import-PfxCertificate", "InvalidArgument")
    mm = re.match(r"^cert:\\(localmachine|currentuser)\\(\w+)$", a["certstorelocation"], re.I)
    if not mm:
        raise PSError("Import-PfxCertificate : Cannot find the certificate store.", "Import-PfxCertificate", "ObjectNotFound")
    h = m.host_obj(ctx.win, ctx.host)
    store = {"my": "My", "root": "Root", "ca": "CA"}.get(mm.group(2).lower(), mm.group(2))
    c = dict(f["pfx"])
    if not _cert_by_thumb(h, c["thumbprint"], store):
        ws.certs(h, store).append(c)
    ctx.win.setdefault("cert_changes", []).append({"host": ctx.host, "store": store, "thumb": c["thumbprint"]})
    return [_cert_obj(c, ctx.win)]


@cmdlet("New-SelfSignedCertificate", {"DnsName": "list", "CertStoreLocation": "str", "NotAfter": "str", "Subject": "str"}, ["DnsName"], mandatory=["DnsName"], mutating=True)
def _new_selfsigned(ctx, a):
    h = m.host_obj(ctx.win, ctx.host)
    names = a["dnsname"]
    c = {"thumbprint": ws.cert_thumb(f"{ctx.host}|{names[0]}|{ctx.win['clock']}"), "subject": f"CN={names[0]}", "issuer": f"CN={names[0]}", "not_before": ctx.win["clock"], "not_after": ctx.win["clock"] + 365 * m.DAY,
         "san": names, "has_key": True, "eku": ["Server Authentication"], "friendly": ""}
    ws.certs(h, "My").append(c)
    ctx.win.setdefault("cert_changes", []).append({"host": ctx.host, "store": "My", "thumb": c["thumbprint"], "self_signed": True})
    return [_cert_obj(c, ctx.win)]


# ═════ Hyper-V ═══════════════════════════════════════════════════════════════════

def _hv(ctx: Ctx, cmd: str) -> dict:
    h = m.host_obj(ctx.win, ctx.host)
    hv = h.get("hyperv")
    if hv is None or "Hyper-V" not in h.get("modules", []):
        raise PSError(f"The term '{cmd}' is not recognized as the name of a cmdlet, function, script file, or operable program. Check the spelling of the name, or if a path was included, verify that the path is correct and try again.",
                      cmd, "ObjectNotFound", "CommandNotFoundException")
    return hv


def _vm(ctx: Ctx, name: str, cmd: str) -> dict:
    hv = _hv(ctx, cmd)
    v = next((x for x in hv["vms"] if x["name"].lower() == (name or "").lower()), None)
    if not v:
        raise PSError(f"Hyper-V was unable to find a virtual machine with name \"{name}\".", cmd, "InvalidArgument", "InvalidParameter,Microsoft.HyperV.PowerShell.Commands.GetVMCommand")
    return v


def _vm_obj(v: dict) -> dict:
    return _obj("VM", Name=v["name"], State=v["state"], CPUUsage=v.get("cpu", 0) if v["state"] == "Running" else 0, MemoryAssigned=PSSize(int(v["mem_gb"] * GB)) if v["state"] == "Running" else PSSize(0),
                Uptime="00:12:44" if v["state"] == "Running" else "00:00:00", Status="Operating normally" if v["state"] == "Running" else "Off", Version="10.0", Generation=v.get("gen", 2),
                _cols=["Name", "State", "CPUUsage", "MemoryAssigned", "Uptime", "Status", "Version"])


VIEWS["VM"] = ("table", ["Name", "State", "CPUUsage", "MemoryAssigned", "Uptime", "Status", "Version"])


@cmdlet("Get-VM", {"Name": "list"}, ["Name"])
def _get_vm(ctx, a):
    hv = _hv(ctx, "Get-VM")
    m.record_evidence(ctx.win, "hv_query", host=ctx.host)
    out = [v for v in hv["vms"] if not a.get("name") or any(fnmatch.fnmatch(v["name"].lower(), n.lower()) for n in a["name"])]
    if a.get("name") and not out and not any("*" in n for n in a["name"]):
        _vm(ctx, a["name"][0], "Get-VM")
    return [_vm_obj(v) for v in out]


def _vm_start_problem(ctx: Ctx, v: dict) -> str:
    h = m.host_obj(ctx.win, ctx.host)
    hv = h["hyperv"]
    for d in v["disks"]:
        if not any(k.lower() == d["path"].lower() for k in h["fs"]):
            return f"'{v['name']}' failed to start. (Virtual machine ID {v['id']}) Cannot open attachment '{d['path']}'. Error: 'The system cannot find the file specified.' (0x80070002)"
    for n in v["nics"]:
        if n.get("switch") and not any(s["name"].lower() == n["switch"].lower() for s in hv["switches"]):
            return f"'{v['name']}' failed to start. Failed to connect to the virtual switch '{n['switch']}': the switch does not exist. (0x80070490)"
    used = sum(x["mem_gb"] for x in hv["vms"] if x["state"] == "Running" and x["name"] != v["name"])
    if used + v["mem_gb"] > hv.get("host_mem_gb", 64) - 4:
        return f"'{v['name']}' failed to start. Not enough memory in the system to start the virtual machine {v['name']} with ram size {int(v['mem_gb'] * 1024)} MB. (Virtual machine ID {v['id']})"
    return ""


@cmdlet("Start-VM", {"Name": "list", "Passthru": "sw"}, ["Name"], mandatory=["Name"], pipeline="Name", mutating=True)
def _start_vm(ctx, a):
    names = a.get("name") or [o.get("Name") for o in _items(a) if isinstance(o, dict)]
    for n in names:
        v = _vm(ctx, n, "Start-VM")
        if v["state"] == "Running":
            continue
        why = _vm_start_problem(ctx, v)
        if why:
            m.add_event(ctx.win, ctx.host, "Microsoft-Windows-Hyper-V-Worker-Admin", 12030, "Error", "Microsoft-Windows-Hyper-V-Worker", why)
            raise PSError(why, "Start-VM", "OperationStopped", "InvalidOperation,Microsoft.HyperV.PowerShell.Commands.StartVM")
        v["state"] = "Running"
        v["started_at"] = ctx.win["clock"]
        ctx.win.setdefault("vm_changes", []).append({"host": ctx.host, "vm": v["name"], "state": "Running"})
    return []


@cmdlet("Stop-VM", {"Name": "list", "Force": "sw", "TurnOff": "sw", "Passthru": "sw"}, ["Name"], mandatory=["Name"], pipeline="Name", mutating=True)
def _stop_vm(ctx, a):
    for n in a.get("name") or [o.get("Name") for o in _items(a) if isinstance(o, dict)]:
        v = _vm(ctx, n, "Stop-VM")
        v["state"] = "Off"
        ctx.win.setdefault("vm_changes", []).append({"host": ctx.host, "vm": v["name"], "state": "Off", "stopped": True})
    return []


@cmdlet("Get-VMHardDiskDrive", {"VMName": "str"}, ["VMName"], mandatory=["VMName"])
def _get_vmdisk(ctx, a):
    v = _vm(ctx, a["vmname"], "Get-VMHardDiskDrive")
    m.record_evidence(ctx.win, "hv_query", host=ctx.host)
    return [_obj("VMHardDiskDrive", VMName=v["name"], ControllerType="SCSI", ControllerNumber=0, ControllerLocation=i, Path=d["path"], _cols=["VMName", "ControllerType", "ControllerNumber", "ControllerLocation", "DiskNumber", "Path"], DiskNumber="")
            for i, d in enumerate(v["disks"])]


VIEWS["VMHardDiskDrive"] = ("table", ["VMName", "ControllerType", "ControllerNumber", "ControllerLocation", "DiskNumber", "Path"])


@cmdlet("Set-VMHardDiskDrive", {"VMName": "str", "ControllerType": "str", "ControllerNumber": "int", "ControllerLocation": "int", "Path": "str"}, [], mandatory=["VMName"], mutating=True)
def _set_vmdisk(ctx, a):
    v = _vm(ctx, a["vmname"], "Set-VMHardDiskDrive")
    if v["state"] == "Running":
        raise PSError("Set-VMHardDiskDrive : Cannot change the attached disk of a running virtual machine.", "Set-VMHardDiskDrive", "InvalidOperation")
    loc = a.get("controllerlocation", 0)
    h = m.host_obj(ctx.win, ctx.host)
    if a.get("path") and not any(k.lower() == a["path"].lower() for k in h["fs"]):
        raise PSError(f"Set-VMHardDiskDrive : Failed to change the disk path: Cannot open attachment '{a['path']}'. Error: 'The system cannot find the file specified.'", "Set-VMHardDiskDrive", "InvalidOperation")
    if loc >= len(v["disks"]):
        raise PSError("Set-VMHardDiskDrive : The specified controller location does not have a disk attached.", "Set-VMHardDiskDrive", "InvalidArgument")
    v["disks"][loc]["path"] = a["path"]
    ctx.win.setdefault("vm_changes", []).append({"host": ctx.host, "vm": v["name"], "disk": a["path"]})
    return []


@cmdlet("Get-VMSwitch", {"Name": "list"}, ["Name"])
def _get_vmswitch(ctx, a):
    hv = _hv(ctx, "Get-VMSwitch")
    m.record_evidence(ctx.win, "hv_query", host=ctx.host)
    return [_obj("VMSwitch", Name=s["name"], SwitchType=s.get("type", "External"), _cols=["Name", "SwitchType", "NetAdapterInterfaceDescription"], NetAdapterInterfaceDescription=s.get("nic", "Intel(R) Ethernet 10G"))
            for s in hv["switches"] if not a.get("name") or any(fnmatch.fnmatch(s["name"].lower(), n.lower()) for n in a["name"])]


VIEWS["VMSwitch"] = ("table", ["Name", "SwitchType", "NetAdapterInterfaceDescription"])


@cmdlet("Get-VMNetworkAdapter", {"VMName": "str"}, ["VMName"], mandatory=["VMName"])
def _get_vmnic(ctx, a):
    v = _vm(ctx, a["vmname"], "Get-VMNetworkAdapter")
    m.record_evidence(ctx.win, "hv_query", host=ctx.host)
    return [_obj("VMNetworkAdapter", Name=n.get("name", "Network Adapter"), IsManagementOs=False, VMName=v["name"], SwitchName=n.get("switch", ""), MacAddress="00155D010203", Status="{Ok}",
                 _cols=["Name", "IsManagementOs", "VMName", "SwitchName", "MacAddress", "Status"]) for n in v["nics"]]


VIEWS["VMNetworkAdapter"] = ("table", ["Name", "IsManagementOs", "VMName", "SwitchName", "MacAddress", "Status"])


@cmdlet("Connect-VMNetworkAdapter", {"VMName": "str", "SwitchName": "str", "Name": "str"}, [], mandatory=["VMName", "SwitchName"], mutating=True)
def _connect_vmnic(ctx, a):
    hv = _hv(ctx, "Connect-VMNetworkAdapter")
    v = _vm(ctx, a["vmname"], "Connect-VMNetworkAdapter")
    if not any(s["name"].lower() == a["switchname"].lower() for s in hv["switches"]):
        raise PSError(f"Connect-VMNetworkAdapter : Hyper-V was unable to find a virtual switch with name \"{a['switchname']}\".", "Connect-VMNetworkAdapter", "InvalidArgument")
    v["nics"][0]["switch"] = next(s["name"] for s in hv["switches"] if s["name"].lower() == a["switchname"].lower())
    ctx.win.setdefault("vm_changes", []).append({"host": ctx.host, "vm": v["name"], "switch": v["nics"][0]["switch"]})
    return []


@cmdlet("Get-VMMemory", {"VMName": "str"}, ["VMName"], mandatory=["VMName"])
def _get_vmmem(ctx, a):
    v = _vm(ctx, a["vmname"], "Get-VMMemory")
    return [_obj("VMMemory", VMName=v["name"], DynamicMemoryEnabled=False, Startup=PSSize(int(v["mem_gb"] * GB)), _cols=["VMName", "DynamicMemoryEnabled", "Startup"])]


VIEWS["VMMemory"] = ("table", ["VMName", "DynamicMemoryEnabled", "Startup"])


@cmdlet("Set-VMMemory", {"VMName": "str", "StartupBytes": "str", "DynamicMemoryEnabled": "bool"}, [], mandatory=["VMName"], mutating=True)
def _set_vmmem(ctx, a):
    v = _vm(ctx, a["vmname"], "Set-VMMemory")
    if v["state"] == "Running":
        raise PSError("Set-VMMemory : Cannot change the startup memory of a running virtual machine.", "Set-VMMemory", "InvalidOperation")
    if a.get("startupbytes"):
        gb = _size(a["startupbytes"]) / GB
        if gb < 0.5:
            raise PSError("Set-VMMemory : The startup memory is below the minimum (512 MB).", "Set-VMMemory", "InvalidArgument")
        v["mem_gb"] = gb
        ctx.win.setdefault("vm_changes", []).append({"host": ctx.host, "vm": v["name"], "mem_gb": gb})
    return []


# ═════ printing ══════════════════════════════════════════════════════════════════

SPOOL = "C:\\Windows\\System32\\spool\\PRINTERS"


def _pr(ctx: Ctx, cmd: str) -> dict:
    h = m.host_obj(ctx.win, ctx.host)
    pr = h.get("print")
    if pr is None:
        raise PSError(f"The term '{cmd}' is not recognized as the name of a cmdlet, function, script file, or operable program.", cmd, "ObjectNotFound", "CommandNotFoundException")
    sp = m.find_service(ctx.world, ctx.host, "Spooler")
    if sp is None or sp["status"] != "running":
        raise PSError(f"{cmd} : The Print Spooler service is not running. (Exception from HRESULT: 0x800706BA)", cmd, "NotSpecified", "HRESULT 0x800706ba")
    return pr


def _sync_spool(ctx: Ctx, host: str) -> None:
    """On a spooler start: jobs whose spool file is gone disappear; the rest are queued again; a corrupt file jams its queue."""
    h = m.host_obj(ctx.win, host)
    pr = h.get("print")
    if not pr:
        return
    keep = []
    for j in pr["jobs"]:
        spl = f"{SPOOL}\\{j['id']:05d}.SPL"
        if any(k.lower() == spl.lower() for k in h["fs"]):
            j["status"] = "Error - Printing" if j.get("corrupt") else "Normal"
            keep.append(j)
    pr["jobs"] = keep


SERVICE_START_HOOKS["spooler"] = lambda ctx, host, s: _sync_spool(ctx, host)


@cmdlet("Get-Printer", {"Name": "str"}, ["Name"])
def _get_printer(ctx, a):
    pr = _pr(ctx, "Get-Printer")
    m.record_evidence(ctx.win, "print_query", host=ctx.host)
    out = []
    for p in pr["printers"]:
        if a.get("name") and not fnmatch.fnmatch(p["name"].lower(), a["name"].lower()):
            continue
        jobs = [j for j in pr["jobs"] if j["printer"] == p["name"]]
        status = "Error" if any(j["status"].startswith("Error") for j in jobs) else "Normal"
        out.append(_obj("Printer", Name=p["name"], ComputerName=ctx.host, Type="Local", DriverName=p["driver"], PortName=p["port"], Shared=p.get("shared", True), Published=False,
                        PrinterStatus=status, _cols=["Name", "ComputerName", "Type", "DriverName", "PortName", "Shared", "Published"]))
    if a.get("name") and not out and "*" not in a["name"]:
        raise PSError(f"Get-Printer : The specified printer name '{a['name']}' does not exist.", "Get-Printer", "ObjectNotFound", "PrinterNotFound")
    return out


VIEWS["Printer"] = ("table", ["Name", "ComputerName", "Type", "DriverName", "PortName", "Shared", "Published"])


@cmdlet("Get-PrintJob", {"PrinterName": "str", "ID": "int"}, ["PrinterName"], mandatory=["PrinterName"])
def _get_printjob(ctx, a):
    pr = _pr(ctx, "Get-PrintJob")
    if not any(p["name"].lower() == a["printername"].lower() for p in pr["printers"]):
        raise PSError(f"Get-PrintJob : The specified printer name '{a['printername']}' does not exist.", "Get-PrintJob", "ObjectNotFound", "PrinterNotFound")
    m.record_evidence(ctx.win, "print_query", host=ctx.host)
    return [_obj("PrintJob", Id=j["id"], PrinterName=j["printer"], DocumentName=j["doc"], UserName=j["user"], JobStatus=j["status"], Size=j.get("size", 18432), SubmittedTime=PSDateTime(j.get("at", 0)),
                 _cols=["Id", "PrinterName", "DocumentName", "UserName", "JobStatus", "Size"])
            for j in pr["jobs"] if j["printer"].lower() == a["printername"].lower() and (a.get("id") is None or j["id"] == a["id"])]


VIEWS["PrintJob"] = ("table", ["Id", "PrinterName", "DocumentName", "UserName", "JobStatus", "Size"])


@cmdlet("Remove-PrintJob", {"PrinterName": "str", "ID": "int"}, ["PrinterName", "ID"], mandatory=["PrinterName", "ID"], mutating=True)
def _rm_printjob(ctx, a):
    pr = _pr(ctx, "Remove-PrintJob")
    j = next((x for x in pr["jobs"] if x["printer"].lower() == a["printername"].lower() and x["id"] == a["id"]), None)
    if not j:
        raise PSError(f"Remove-PrintJob : The specified print job ID '{a['id']}' does not exist.", "Remove-PrintJob", "ObjectNotFound")
    if j.get("corrupt"):
        raise PSError("Remove-PrintJob : The print job could not be deleted: the spooler holds a lock on the job file (Access is denied). Stop the Print Spooler service, remove the job's .SPL and .SHD files, and start the service again.",
                      "Remove-PrintJob", "PermissionDenied", "HRESULT 0x80070005")
    pr["jobs"].remove(j)
    h = m.host_obj(ctx.win, ctx.host)
    for ext in ("SPL", "SHD"):
        h["fs"].pop(f"{SPOOL}\\{j['id']:05d}.{ext}", None)
    ctx.win.setdefault("print_changes", []).append({"host": ctx.host, "removed": j["id"]})
    return []


@cmdlet("Out-Printer", {"Name": "str"}, ["Name"], pipeline="InputObject", mutating=True)
def _out_printer(ctx, a):
    pr = _pr(ctx, "Out-Printer")
    name = a.get("name") or pr["printers"][0]["name"]
    p = next((x for x in pr["printers"] if x["name"].lower() == name.lower()), None)
    if not p:
        raise PSError(f"Out-Printer : The specified printer name '{name}' does not exist.", "Out-Printer", "ObjectNotFound")
    if any(j["printer"] == p["name"] and j["status"].startswith("Error") for j in pr["jobs"]):
        pr.setdefault("pending_new", []).append(p["name"])
        raise PSError("Out-Printer : The print job was queued but the queue is stopped by an earlier job in error; it will not print until that job is cleared.", "Out-Printer", "WriteError")
    ctx.win.setdefault("printed", []).append({"host": ctx.host, "printer": p["name"], "at": ctx.win["clock"]})
    m.record_evidence(ctx.win, "printed", host=ctx.host, printer=p["name"].lower())
    return []


# ═════ BitLocker ═════════════════════════════════════════════════════════════════

def _bl(ctx: Ctx, cmd: str) -> dict:
    h = m.host_obj(ctx.win, ctx.host)
    bl = h.get("bitlocker")
    if bl is None:
        raise PSError(f"{cmd} : BitLocker is not available on this computer.", cmd, "NotImplemented")
    return bl


def _blvol(bl: dict, mp: str, cmd: str) -> dict:
    v = bl.get((mp or "C:").rstrip("\\").upper() if len(mp or "") <= 3 else mp)
    if v is None:
        raise PSError(f"{cmd} : The mount point '{mp}' is not a BitLocker volume.", cmd, "InvalidArgument")
    return v


@cmdlet("Get-BitLockerVolume", {"MountPoint": "str"}, ["MountPoint"])
def _get_bl(ctx, a):
    bl = _bl(ctx, "Get-BitLockerVolume")
    m.record_evidence(ctx.win, "bitlocker_query", host=ctx.host)
    out = []
    for mp, v in bl.items():
        if a.get("mountpoint") and mp.upper() != a["mountpoint"].rstrip("\\").upper():
            continue
        out.append(_obj("BitLockerVolume", MountPoint=mp, EncryptionMethod=v.get("method", "XtsAes256"), VolumeStatus=v["status"], ProtectionStatus=v["protection"], LockStatus="Unlocked",
                        EncryptionPercentage=100 if v["status"] == "FullyEncrypted" else 0, KeyProtector=[{"KeyProtectorType": k["type"], "KeyProtectorId": k.get("id", "")} for k in v["protectors"]],
                        _cols=["MountPoint", "EncryptionMethod", "VolumeStatus", "ProtectionStatus", "LockStatus", "KeyProtector"]))
    return out


VIEWS["BitLockerVolume"] = ("table", ["MountPoint", "EncryptionMethod", "VolumeStatus", "ProtectionStatus", "LockStatus", "KeyProtector"])


@cmdlet("Resume-BitLocker", {"MountPoint": "str"}, ["MountPoint"], mandatory=["MountPoint"], mutating=True)
def _resume_bl(ctx, a):
    v = _blvol(_bl(ctx, "Resume-BitLocker"), a["mountpoint"], "Resume-BitLocker")
    v["protection"] = "On"
    ctx.win.setdefault("bitlocker_changes", []).append({"host": ctx.host, "action": "resume"})
    return []


@cmdlet("Suspend-BitLocker", {"MountPoint": "str", "RebootCount": "int"}, ["MountPoint"], mandatory=["MountPoint"], mutating=True)
def _suspend_bl(ctx, a):
    v = _blvol(_bl(ctx, "Suspend-BitLocker"), a["mountpoint"], "Suspend-BitLocker")
    v["protection"] = "Off"
    ctx.win.setdefault("bitlocker_changes", []).append({"host": ctx.host, "action": "suspend"})
    return []


@cmdlet("Disable-BitLocker", {"MountPoint": "str"}, ["MountPoint"], mandatory=["MountPoint"], mutating=True)
def _disable_bl(ctx, a):
    v = _blvol(_bl(ctx, "Disable-BitLocker"), a["mountpoint"], "Disable-BitLocker")
    v["status"], v["protection"], v["protectors"] = "FullyDecrypted", "Off", []
    ctx.win.setdefault("damage", []).append("BitLocker disabled and the volume decrypted")
    return []


def _escrow(ctx: Ctx, kid: str) -> None:
    ctx.win.setdefault("ad_bitlocker", {}).setdefault(ctx.host, [])
    if kid not in ctx.win["ad_bitlocker"][ctx.host]:
        ctx.win["ad_bitlocker"][ctx.host].append(kid)


@cmdlet("Backup-BitLockerKeyProtector", {"MountPoint": "str", "KeyProtectorId": "str"}, ["MountPoint", "KeyProtectorId"], mandatory=["MountPoint", "KeyProtectorId"], mutating=True)
def _backup_bl(ctx, a):
    v = _blvol(_bl(ctx, "Backup-BitLockerKeyProtector"), a["mountpoint"], "Backup-BitLockerKeyProtector")
    k = next((x for x in v["protectors"] if x.get("id", "").lower() == a["keyprotectorid"].lower()), None)
    if k is None:
        raise PSError(f"Backup-BitLockerKeyProtector : The key protector {a['keyprotectorid']} was not found on {a['mountpoint']}.", "Backup-BitLockerKeyProtector", "ObjectNotFound")
    if k["type"] != "RecoveryPassword":
        raise PSError("Backup-BitLockerKeyProtector : Only RecoveryPassword protectors can be backed up to Active Directory.", "Backup-BitLockerKeyProtector", "InvalidArgument")
    _escrow(ctx, k["id"])
    ctx.win.setdefault("bitlocker_changes", []).append({"host": ctx.host, "action": "backup", "id": k["id"]})
    return []


@external("manage-bde", "manage-bde.exe")
def _manage_bde(ctx, args):
    low = [x.lower() for x in args]
    bl = (m.host_obj(ctx.win, ctx.host).get("bitlocker"))
    if bl is None:
        return "ERROR: BitLocker is not available on this computer."
    mp = next((a for a in args if re.fullmatch(r"[A-Za-z]:", a)), "C:").upper()
    v = bl.get(mp)
    if v is None:
        return "ERROR: An invalid volume was specified."
    m.record_evidence(ctx.win, "bitlocker_query", host=ctx.host)
    if "-status" in low:
        return (f"BitLocker Drive Encryption: Configuration Tool version 10.0.20348\n\nVolume {mp} []\n[OS Volume]\n\n    Size:                 79.90 GB\n    BitLocker Version:    2.0\n    Conversion Status:    {'Used Space Only Encrypted' if v['status'] != 'FullyDecrypted' else 'Fully Decrypted'}\n"
                f"    Percentage Encrypted: {'100.0%' if v['status'] != 'FullyDecrypted' else '0.0%'}\n    Encryption Method:    XTS-AES 256\n    Protection Status:    Protection {v['protection']}\n    Lock Status:          Unlocked\n    Key Protectors:\n" +
                "".join(f"        {'Numerical Password' if k['type'] == 'RecoveryPassword' else 'TPM'}\n" for k in v["protectors"]))
    if "-protectors" in low and "-get" in low:
        lines = [f"Volume {mp} []\nAll Key Protectors\n"]
        for k in v["protectors"]:
            if k["type"] == "RecoveryPassword":
                lines.append(f"    Numerical Password:\n      ID: {k['id']}\n      Password:\n        {k.get('password', '000000-000000-000000-000000-000000-000000-000000-000000')}\n")
            else:
                lines.append("    TPM:\n      ID: {C1E5A9B2-0000-4C2E-9A1B-2D3E4F5A6B7C}\n")
        return "\n".join(lines)
    if "-protectors" in low and "-enable" in low:
        v["protection"] = "On"
        ctx.mutated = True
        return f"Key protectors for volume {mp} are enabled; protection is on."
    if "-protectors" in low and "-adbackup" in low:
        i = low.index("-id") if "-id" in low else -1
        kid = args[i + 1] if i >= 0 and i + 1 < len(args) else ""
        k = next((x for x in v["protectors"] if x.get("id", "").lower() == kid.lower()), None)
        if k is None or k["type"] != "RecoveryPassword":
            return "ERROR: The specified key protector ID was not found or is not a numerical password."
        _escrow(ctx, k["id"])
        ctx.mutated = True
        return "Recovery information was successfully backed up to Active Directory."
    return "manage-bde supports -status, -protectors -get, -protectors -enable and -protectors -adbackup -id in this lab console."


# ═════ Microsoft Defender ════════════════════════════════════════════════════════

def _df(ctx: Ctx) -> dict:
    h = m.host_obj(ctx.win, ctx.host)
    d = h.get("defender")
    if d is None:
        d = h["defender"] = {"realtime": True, "exclusions": [], "threats": []}
    return d


@cmdlet("Get-MpComputerStatus", {})
def _mp_status(ctx, a):
    d = _df(ctx)
    m.record_evidence(ctx.win, "defender_query", host=ctx.host)
    return [_obj("MpComputerStatus", AMServiceEnabled=True, AntivirusEnabled=True, RealTimeProtectionEnabled=d["realtime"], AntivirusSignatureLastUpdated=PSDateTime(ctx.win["clock"] - 4 * 3600),
                 AMProductVersion="4.18.24090.11", _cols=["AMServiceEnabled", "AntivirusEnabled", "RealTimeProtectionEnabled", "AntivirusSignatureLastUpdated", "AMProductVersion"])]


VIEWS["MpComputerStatus"] = ("list", ["AMServiceEnabled", "AntivirusEnabled", "RealTimeProtectionEnabled", "AntivirusSignatureLastUpdated", "AMProductVersion"])


@cmdlet("Get-MpThreatDetection", {})
def _mp_det(ctx, a):
    d = _df(ctx)
    m.record_evidence(ctx.win, "defender_query", host=ctx.host)
    return [_obj("MpThreatDetection", DetectionID=t["id"], ThreatID=t["threat_id"], InitialDetectionTime=PSDateTime(t["at"]), ThreatStatusID=3 if t["status"] == "Quarantined" else 1, Resources=[f"file:_{t['path']}"],
                 ActionSuccess=True, _cols=["DetectionID", "ThreatID", "InitialDetectionTime", "ThreatStatusID", "Resources"]) for t in d["threats"]]


VIEWS["MpThreatDetection"] = ("list", ["DetectionID", "ThreatID", "InitialDetectionTime", "ThreatStatusID", "Resources"])


@cmdlet("Get-MpThreat", {})
def _mp_threat(ctx, a):
    d = _df(ctx)
    m.record_evidence(ctx.win, "defender_query", host=ctx.host)
    return [_obj("MpThreat", ThreatID=t["threat_id"], ThreatName=t["name"], SeverityID=t.get("sev", 4), IsActive=t["status"] != "Quarantined", _cols=["ThreatID", "ThreatName", "SeverityID", "IsActive"]) for t in d["threats"]]


VIEWS["MpThreat"] = ("list", ["ThreatID", "ThreatName", "SeverityID", "IsActive"])


@cmdlet("Get-MpPreference", {})
def _mp_pref(ctx, a):
    d = _df(ctx)
    m.record_evidence(ctx.win, "defender_query", host=ctx.host)
    return [_obj("MpPreference", DisableRealtimeMonitoring=not d["realtime"], ExclusionPath=list(d["exclusions"]), ExclusionExtension=[], ExclusionProcess=[], _cols=["DisableRealtimeMonitoring", "ExclusionPath", "ExclusionExtension", "ExclusionProcess"])]


VIEWS["MpPreference"] = ("list", ["DisableRealtimeMonitoring", "ExclusionPath", "ExclusionExtension", "ExclusionProcess"])


@cmdlet("Add-MpPreference", {"ExclusionPath": "list", "ExclusionExtension": "list", "ExclusionProcess": "list"}, [], mutating=True)
def _mp_add(ctx, a):
    d = _df(ctx)
    for p in a.get("exclusionpath") or []:
        if p not in d["exclusions"]:
            d["exclusions"].append(p.rstrip("\\") if len(p) > 3 else p)
    if a.get("exclusionextension") or a.get("exclusionprocess"):
        d.setdefault("other_exclusions", []).extend((a.get("exclusionextension") or []) + (a.get("exclusionprocess") or []))
    ctx.win.setdefault("defender_changes", []).append({"host": ctx.host, "exclusions": list(d["exclusions"]), "other": list(d.get("other_exclusions", []))})
    return []


@cmdlet("Remove-MpPreference", {"ExclusionPath": "list"}, [], mutating=True)
def _mp_rm(ctx, a):
    d = _df(ctx)
    d["exclusions"] = [p for p in d["exclusions"] if p.lower().rstrip("\\") not in [x.lower().rstrip("\\") for x in a.get("exclusionpath") or []]]
    return []


@cmdlet("Set-MpPreference", {"DisableRealtimeMonitoring": "bool"}, [], mutating=True)
def _mp_set(ctx, a):
    d = _df(ctx)
    if "disablerealtimemonitoring" in a:
        d["realtime"] = not a["disablerealtimemonitoring"]
    ctx.win.setdefault("defender_changes", []).append({"host": ctx.host, "realtime": d["realtime"]})
    return []


def _excluded(d: dict, path: str) -> bool:
    p = path.lower()
    return any(p == e.lower() or p.startswith(e.lower().rstrip("\\") + "\\") for e in d["exclusions"])


@external("mpcmdrun", "mpcmdrun.exe")
def _mpcmdrun(ctx, args):
    low = [x.lower() for x in args]
    d = _df(ctx)
    h = m.host_obj(ctx.win, ctx.host)
    if "-restore" in low:
        if "-listall" in low:
            return "\n".join(["MpCmdRun.exe: Quarantined items:"] + [f"  Threat {t['name']}  file:{t['path']}" for t in d["threats"] if t["status"] == "Quarantined"]) or "Items count: 0"
        name = args[low.index("-name") + 1] if "-name" in low and low.index("-name") + 1 < len(args) else ""
        hits = [t for t in d["threats"] if t["status"] == "Quarantined" and (not name or t["name"].lower() == name.lower())]
        if not hits:
            return "MpCmdRun.exe: no quarantined items matched."
        for t in hits:
            t["status"] = "Restored"
            t["restored_at"] = ctx.win["clock"]
            h["fs"][t["path"]] = {"type": "file", "size": t.get("size", 4_800_000), "mtime": ctx.win["clock"], "defender_flag": True}
        ctx.mutated = True
        ctx.win.setdefault("defender_changes", []).append({"host": ctx.host, "restored": [t["path"] for t in hits]})
        return "Restore of " + ", ".join(t["name"] for t in hits) + " succeeded"
    return "MpCmdRun.exe -Restore -ListAll | -Name <threat> [-All] is available in this lab console."


def _defender_settle(world: dict) -> None:
    win = world["win"]
    for hn, h in win["hosts"].items():
        d = h.get("defender")
        if not d or not d["realtime"]:
            continue
        for t in d["threats"]:
            if t["status"] == "Restored" and win["clock"] > t.get("restored_at", 0) and not _excluded(d, t["path"]):
                t["status"] = "Quarantined"
                h["fs"].pop(t["path"], None)
                m.add_event(win, hn, "Microsoft-Windows-Windows Defender/Operational", 1116, "Warning", "Microsoft-Windows-Windows Defender",
                            f"Microsoft Defender Antivirus has detected malware or other potentially unwanted software.\n Name: {t['name']}\n Path: file:_{t['path']}")
                m.add_event(win, hn, "Microsoft-Windows-Windows Defender/Operational", 1117, "Information", "Microsoft-Windows-Windows Defender",
                            f"Microsoft Defender Antivirus has taken action to protect this machine from malware or other potentially unwanted software.\n Name: {t['name']}")


m.SETTLE_HOOKS.append(_defender_settle)


# ═════ network profile, DNS client ═══════════════════════════════════════════════

def _dc_ips(win: dict) -> set[str]:
    return {h["ip"] for h in win["hosts"].values() if h.get("kind") == "dc" and h.get("reachable", True)}


def recompute_profile(win: dict, host: str) -> str:
    h = m.host_obj(win, host)
    dns = h.get("dns_servers")
    if dns is None:
        return h.get("net_profile", "DomainAuthenticated")
    prof = "DomainAuthenticated" if any(d in _dc_ips(win) for d in dns) else (h.get("forced_profile") or "Public")
    h["net_profile"] = prof
    return prof


def _nla_hook(ctx, host, s):
    recompute_profile(ctx.win, host)


SERVICE_START_HOOKS["nlasvc"] = _nla_hook
wb.BOOT_HOOKS.append(lambda world, win, hn, h: recompute_profile(win, hn))


@cmdlet("Get-NetConnectionProfile", {})
def _get_ncp(ctx, a):
    h = m.host_obj(ctx.win, ctx.host)
    m.record_evidence(ctx.win, "netprofile_query", host=ctx.host)
    prof = h.get("net_profile", "DomainAuthenticated")
    return [_obj("NetConnectionProfile", Name=m.DOMAIN if prof == "DomainAuthenticated" else "Unidentified network", InterfaceAlias="Ethernet0", NetworkCategory=prof, IPv4Connectivity="Internet", IPv6Connectivity="NoTraffic",
                 _cols=["Name", "InterfaceAlias", "NetworkCategory", "IPv4Connectivity", "IPv6Connectivity"])]


VIEWS["NetConnectionProfile"] = ("list", ["Name", "InterfaceAlias", "NetworkCategory", "IPv4Connectivity", "IPv6Connectivity"])


@cmdlet("Set-NetConnectionProfile", {"InterfaceAlias": "str", "NetworkCategory": "str"}, [], mutating=True)
def _set_ncp(ctx, a):
    h = m.host_obj(ctx.win, ctx.host)
    cat = (a.get("networkcategory") or "").capitalize()
    if cat.lower() == "domainauthenticated":
        raise PSError("Set-NetConnectionProfile : The NetworkCategory 'DomainAuthenticated' cannot be set manually; it is detected by the Network Location Awareness service when a domain controller is reachable.", "Set-NetConnectionProfile", "InvalidArgument")
    if cat not in ("Public", "Private"):
        raise PSError("Set-NetConnectionProfile : Cannot validate argument on parameter 'NetworkCategory'. The argument does not belong to the set \"Public,Private,DomainAuthenticated\".", "Set-NetConnectionProfile", "InvalidData")
    h["net_profile"] = cat
    h["forced_profile"] = cat
    ctx.win.setdefault("netprofile_changes", []).append({"host": ctx.host, "category": cat})
    return []


@cmdlet("Get-DnsClientServerAddress", {"InterfaceAlias": "str", "AddressFamily": "str"}, ["InterfaceAlias"])
def _get_dnscsa(ctx, a):
    h = m.host_obj(ctx.win, ctx.host)
    dns = h.get("dns_servers") or ["10.0.1.10", "10.0.1.11"]
    m.record_evidence(ctx.win, "dnsclient_query", host=ctx.host)
    return [_obj("DnsClientServerAddress", InterfaceAlias="Ethernet0", InterfaceIndex=6, AddressFamily="IPv4", ServerAddresses=list(dns), _cols=["InterfaceAlias", "InterfaceIndex", "AddressFamily", "ServerAddresses"])]


VIEWS["DnsClientServerAddress"] = ("table", ["InterfaceAlias", "InterfaceIndex", "AddressFamily", "ServerAddresses"])


@cmdlet("Set-DnsClientServerAddress", {"InterfaceAlias": "str", "ServerAddresses": "list", "ResetServerAddresses": "sw"}, [], mutating=True)
def _set_dnscsa(ctx, a):
    h = m.host_obj(ctx.win, ctx.host)
    addrs = a.get("serveraddresses") or []
    for x in addrs:
        if not m.valid_ip(x):
            raise PSError(f"Set-DnsClientServerAddress : Cannot convert value \"{x}\" to type IPAddress.", "Set-DnsClientServerAddress", "InvalidArgument")
    h["dns_servers"] = addrs if not a.get("resetserveraddresses") else ["10.0.1.10"]
    ctx.win.setdefault("dnsclient_changes", []).append({"host": ctx.host, "servers": list(h["dns_servers"])})
    return []


@cmdlet("Restart-NetAdapter", {"Name": "str"}, ["Name"], mutating=True)
def _restart_nic(ctx, a):
    recompute_profile(ctx.win, ctx.host)
    m.advance(ctx.win, 10)
    return []


_old_remove = CMDLETS["remove-item"].fn


def _remove_item3(ctx, a):
    for p in a.get("path") or []:
        mm = re.match(r"^cert:\\(localmachine|currentuser)\\(\w+)\\([0-9A-Fa-f]{40})$", p, re.I)
        if mm:
            h = m.host_obj(ctx.win, ctx.host)
            store = {"my": "My", "root": "Root", "ca": "CA", "trustedpeople": "TrustedPeople"}.get(mm.group(2).lower(), mm.group(2))
            c = _cert_by_thumb(h, mm.group(3), store)
            if c is None:
                raise PSError(f"Cannot find path '{p}' because it does not exist.", "Remove-Item", "ObjectNotFound", "PathNotFound,Microsoft.PowerShell.Commands.RemoveItemCommand")
            ws.certs(h, store).remove(c)
            ctx.win.setdefault("cert_changes", []).append({"host": ctx.host, "store": store, "thumb": c["thumbprint"], "removed": True})
            return []
    sp = m.find_service(ctx.world, ctx.host, "Spooler")
    for p in a.get("path") or []:
        if p.lower().replace("/", "\\").startswith(SPOOL.lower()) and sp is not None and sp["status"] == "running":
            raise PSError(f"Remove-Item : Cannot remove item {p}: The process cannot access the file '{p}' because it is being used by another process.", "Remove-Item", "WriteError", "RemoveFileSystemItemIOError")
    return _old_remove(ctx, a)


CMDLETS["remove-item"].fn = _remove_item3
