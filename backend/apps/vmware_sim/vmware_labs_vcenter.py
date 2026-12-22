"""vCenter labs: certificates, appliance disks and database, SSO, VAMI patching, RBAC, linked mode, content library,
the New VM wizard, and template conversion / deployment.

Registers its labs into `vmware_labs.LABS` and its operations into `vmware_ops` on import. What matters is DERIVED from
the inventory every time it is read, never stored as a flag the learner could flip:

- the machine SSL certificate is valid or not by its expiry against the clock, and a renewed certificate is only used
  by a service once that service restarts (each service remembers which certificate serial it loaded);
- the appliance's /storage/seat usage follows the task/event retention policy, and the partition can only grow into
  space the learner first added to the appliance VM's virtual disk; vpxd refuses to start while it is 95% full;
- an SSO account is usable only when it is neither locked nor password-expired, and the lockout policy is a setting;
- patching is a lifecycle (check, stage, install behind a backup or snapshot precheck, reboot);
- a user's effective role on an object comes from the most specific permission on the object or an ancestor that
  propagates (VM -> datacenter -> vCenter), so granting at one level and overriding at another both work;
- joining a linked vCenter is refused while the other appliance's clock is more than five minutes off or while the
  SSO domain is wrong.

Modelled simplifications (also in each scenario's `limitations`; not compared with a real vCenter or ESXi host):
- retention changes free database space immediately (a real vCenter frees it at the next purge run);
- the partition and certificate arithmetic is simplified (one /storage/seat partition, one machine certificate);
- "join" stands in for the SSO repoint/converge procedure of a real linked-mode setup;
- password strength is a fixed policy (length 8, mixed case, digit, symbol), and sign-in itself is not exercised.
"""

from __future__ import annotations

import re
import time

from . import vmware_labs as vl
from .vmware_ops import operation

DAY = 86400.0
VCSA = "vcsa-01"
SEAT = "/storage/seat"
SEAT_BASE_GB = 8.0
SEAT_PER_RETENTION_DAY_GB = 0.0935
DB_REFUSE_PCT = 95.0
DB_OK_PCT = 80.0
CERT_MIN_DAYS = 30
CERT_MAX_DAYS = 730
MIN_RETENTION_DAYS = 30
NTP_SERVER = "ntp.fixitlab.local"
SKEW_OK_S = 300
LOCAL_FQDN = "vcenter.fixitlab.local"
DR_FQDN = "vc-dr.fixitlab.local"
SSO_DOMAIN = "vsphere.local"
CURRENT_PATCH = "7.0.3.01000"
TARGET_PATCH = "7.0.3.01200"
ADMIN_USER = "administrator@vsphere.local"
SERVICES = (("vmware-vpxd", "VMware vCenter Server"), ("vsphere-ui", "vSphere Client"), ("vmware-sts", "VMware Security Token Service"))
SERVICE_NAMES = tuple(n for n, _ in SERVICES)
ADMINISH = ("Administrator", "Virtual Machine Administrator", "Network Administrator", "Storage Administrator")
VM_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
HOSTNAME_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
IPV4_RE = re.compile(r"^(25[0-5]|2[0-4]\d|1?\d?\d)(\.(25[0-5]|2[0-4]\d|1?\d?\d)){3}$")

ROLE_PRIVS = {
    "Administrator": ["All Privileges"],
    "Read Only": ["System.Anonymous", "System.View", "System.Read"],
    "No Access": [],
    "Virtual Machine User": ["Virtual machine.Interaction", "Virtual machine.Snapshot management"],
    "Virtual Machine Power User": ["Virtual machine.Interaction", "Virtual machine.Configuration",
                                   "Virtual machine.Snapshot management", "Datastore.Browse"],
    "Virtual Machine Administrator": ["Virtual machine.*", "Datastore.*", "Network.Assign", "Resource.*"],
    "Network Administrator": ["Network.*", "Host.Config.Network", "dvPort group.*"],
    "Storage Administrator": ["Datastore.*", "Host.Config.Storage", "Profile-driven storage.*"],
}


def _err(msg: str) -> dict:
    return {"ok": False, "error": msg}


def _ok(msg: str, target: str = "", **extra) -> dict:
    return {"ok": True, "message": msg, "target": target, **extra}


def _num(value, name: str, lo: float, hi: float) -> int:
    if isinstance(value, bool) or value in (None, ""):
        raise ValueError(f"{name} is required")
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a whole number") from None
    if not lo <= n <= hi:
        raise ValueError(f"{name} must be between {lo} and {hi}")
    return n


def op(action: str, task: str | None = None):
    """`vmware_ops.operation` that turns a ValueError raised for a bad input into a readable refusal."""
    def wrap(fn):
        def safe(state, p, ctx):
            try:
                return fn(state, p, ctx)
            except ValueError as exc:
                return _err(str(exc))
        operation(action, task)(safe)
        return fn
    return wrap


def _now() -> float:
    return time.time()


def _iso(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts if ts is not None else _now()))


# ── vCenter model ───────────────────────────────────────────────────────────

def default_vcenter() -> dict:
    now = _now()
    return {
        "fqdn": LOCAL_FQDN,
        "cert": {"subject": LOCAL_FQDN, "issuer": "VMCA", "serial": 1, "not_before_ts": now - 30 * DAY,
                 "not_after_ts": now + 700 * DAY, "renewed_at": None},
        "services": {n: {"label": label, "running": True, "loaded_serial": 1} for n, label in SERVICES},
        "db": {"retention_days": 180},
        "partitions": [
            {"mount": "/", "label": "Root", "disk": "Hard disk 1", "size_gb": 48.0, "fixed_used_gb": 21.0},
            {"mount": SEAT, "label": "Database (seat)", "disk": "Hard disk 6", "size_gb": 50.0, "fixed_used_gb": None},
        ],
        "sso": {"domain": SSO_DOMAIN, "policy": {"max_failed": 5, "interval_s": 180, "unlock_s": 900},
                "password_policy": {"min_length": 8, "lifetime_days": 90}},
        "backup": {"last_ts": None, "location": None},
        "elm": {"peer_fqdn": DR_FQDN, "peer_domain": "dr.local", "peer_skew_s": 0, "peer_ntp": None, "joined": False},
    }


def vc(state: dict) -> dict:
    return state.setdefault("vcenter", default_vcenter())


def vcsa_vm(state: dict) -> dict:
    return vl._vm(state, VCSA)


def seat(state: dict) -> dict:
    return next(p for p in vc(state)["partitions"] if p["mount"] == SEAT)


def seat_used_gb(state: dict) -> float:
    p = seat(state)
    used = SEAT_BASE_GB + SEAT_PER_RETENTION_DAY_GB * float(vc(state)["db"]["retention_days"])
    return round(min(used, float(p["size_gb"])), 2)


def seat_used_pct(state: dict) -> float:
    p = seat(state)
    return round(seat_used_gb(state) / float(p["size_gb"]) * 100.0, 1) if p["size_gb"] else 100.0


def partition_view(state: dict, p: dict) -> dict:
    used = seat_used_gb(state) if p["mount"] == SEAT else float(p.get("fixed_used_gb") or 0)
    vm = vcsa_vm(state)
    disk = next((d for d in (vm.get("disks") or []) if d.get("label") == p["disk"]), None) if vm else None
    cap = float(disk["capacity_gb"]) if disk else float(p["size_gb"])
    return {**p, "used_gb": round(used, 2), "used_pct": round(used / float(p["size_gb"]) * 100.0, 1) if p["size_gb"] else 100.0,
            "disk_capacity_gb": cap, "unallocated_gb": round(max(0.0, cap - float(p["size_gb"])), 2)}


def cert_valid(state: dict, min_days: float = 0) -> bool:
    return vc(state)["cert"]["not_after_ts"] > _now() + min_days * DAY


def _alarm_set(state: dict, aid: str, name: str, entity: str, on: bool, severity: str = "critical") -> None:
    alarms = state.setdefault("alarms", [])
    have = next((a for a in alarms if a.get("id") == aid), None)
    if on and not have:
        vl._alarm(state, aid, name, entity, severity)
    elif not on and have:
        state["alarms"] = [a for a in alarms if a.get("id") != aid]


def enrich(state: dict) -> None:
    """Defaults every console panel reads (runs for every session; the persisted state is untouched until an op runs)."""
    if "vcenter" not in state:
        state["vcenter"] = default_vcenter()
    v = state["vcenter"]
    vami = state.setdefault("vami", {})
    vami.setdefault("version", CURRENT_PATCH if state.get("vcenter_lab") else "7.0.3")
    v["partition_view"] = [partition_view(state, p) for p in v["partitions"]]
    for u in state.get("vcenter_users", []):
        u["sso_status"] = sso_state(u)
    v["cert_view"] = {"valid": cert_valid(state), "days_left": round((v["cert"]["not_after_ts"] - _now()) / DAY, 1),
                      "not_after": _iso(v["cert"]["not_after_ts"]), "not_before": _iso(v["cert"]["not_before_ts"])}
    v["elm"]["local_ntp"] = NTP_SERVER  # shown in Linked vCenter Servers so the learner can read which time source to use
    v["stale_services"] = [n for n, s in v["services"].items() if s.get("running") and s.get("loaded_serial") != v["cert"]["serial"]]


def derive(state: dict) -> None:
    """Physics sessions: keep the legacy banners and the alarms in step with the model."""
    v = vc(state)
    state["vcenter_cert_expired"] = not cert_valid(state)
    state["vcenter_db_full"] = seat_used_pct(state) >= DB_REFUSE_PCT
    locked = [u["username"] for u in state.get("vcenter_users", []) if u.get("locked")]
    state["vcenter_sso_locked"] = ADMIN_USER in locked
    _alarm_set(state, "alm-cert", "vCenter machine SSL certificate has expired", "vCenter", not cert_valid(state))
    _alarm_set(state, "alm-db-full", "vCenter database partition is nearly full", "vCenter", seat_used_pct(state) >= DB_REFUSE_PCT)
    _alarm_set(state, "alm-sso-lock", "SSO account locked", "vCenter", bool(locked))
    vami = state.get("vami") or {}
    if vami.get("target_version"):
        state["vami"]["pending_patches"] = 0 if vami.get("version") == vami["target_version"] else 1
    v["elm"]["peer_in_domain"] = v["elm"]["peer_domain"] == v["sso"]["domain"]


vl.ENRICHERS.append(enrich)
vl.DERIVERS.append(derive)


# ── RBAC model ──────────────────────────────────────────────────────────────

def role_allows(role: str | None, privilege: str) -> bool:
    for granted in ROLE_PRIVS.get(role or "", []):
        if granted == "All Privileges" or granted == privilege:
            return True
        if granted.endswith(".*") and privilege.startswith(granted[:-1]):
            return True
    return False


def _principal_key(principal: str) -> str:
    return (principal or "").strip().lower().split("\\")[-1]


def entity_chain(state: dict, vm: dict) -> list[str]:
    """Most specific first: the VM, its datacenter, the vCenter root."""
    return [vm["name"], "DC-Prod", "vCenter"]


def effective_permission(state: dict, principal: str, vm: dict) -> tuple[str | None, str]:
    """(role, defined-in) of the most specific permission that applies to `principal` on `vm`."""
    key = _principal_key(principal)
    for level in entity_chain(state, vm):
        for perm in state.get("permissions", []):
            if perm.get("entity") != level or _principal_key(perm.get("principal", "")) != key:
                continue
            if level == vm["name"] or perm.get("propagate"):
                return perm.get("role"), level
    return None, ""


def can_operate(state: dict, principal: str, vm_name: str) -> tuple[bool, str]:
    vm = vl._vm(state, vm_name)
    if not vm:
        return False, f"{vm_name} does not exist"
    role, where = effective_permission(state, principal, vm)
    if role is None:
        return False, f"{principal} has no permission on {vm_name}"
    return role_allows(role, "Virtual machine.Interaction"), f"{principal} is '{role}' on {vm_name} (defined on {where})"


# ── inventory helpers ───────────────────────────────────────────────────────

def _find(items: list[dict], key: str, value) -> dict | None:
    return next((i for i in items if i.get(key) == value), None)


def _placement(state: dict, host_id, ds_id, net_id) -> tuple[dict, dict, dict] | str:
    host = _find(state["hosts"], "id", host_id)
    if not host:
        return "Choose a compute resource (host)"
    if host.get("status") != "connected" or host.get("maintenance"):
        return f"{host['name']} cannot run virtual machines right now"
    ds = _find(state["datastores"], "id", ds_id)
    if not ds:
        return "Choose a datastore"
    if ds.get("accessible", True) is False:
        return f"Datastore {ds['name']} is not accessible"
    net = _find(state["networks"], "id", net_id)
    if not net:
        return "Choose a network"
    return host, ds, net


def _new_vm(state: dict, *, name: str, host: dict, ds: dict, net: dict, cpu: int, memory_mb: int, disk_gb: int,
            thin: bool, guest_os: str, guest_os_version: str | None = None, extra: dict | None = None) -> dict:
    from .engine import _enrich_inventory
    need = max(1.0, disk_gb * 0.1) if thin else float(disk_gb)
    if float(ds.get("free_gb", 0)) < need:
        raise ValueError(f"Datastore {ds['name']} has {float(ds.get('free_gb', 0)):.0f} GB free; this VM needs {need:.0f} GB")
    vm_id = f"vm-{re.sub(r'[^a-z0-9]+', '-', name.lower())}-{int(_now()) % 100000}"
    vm = {
        "id": vm_id, "name": name, "host_id": host["id"], "datastore_id": ds["id"], "network_id": net["id"],
        "resource_pool_id": "rp-prod", "power": "poweredOff", "cpu": cpu, "memory_mb": memory_mb, "disk_gb": disk_gb,
        "guest_os": guest_os, "guest_os_version": guest_os_version or guest_os, "ip": "—",
        "hostname": f"{name}.fixitlab.local", "tools": "notRunning", "tools_version": "11333", "hardware_version": "vmx-19",
        "annotation": "", "snapshots": [], "cpu_pct": 0, "mem_pct": 0, "disk_io_mbps": 0, "net_mbps": 0,
        "disk_thin": bool(thin), **(extra or {}),
    }
    state["vms"].append(vm)
    host.setdefault("vms", []).append(vm_id)
    ds.setdefault("vms", []).append(vm_id)
    ds["free_gb"] = round(float(ds["free_gb"]) - need, 1)
    _enrich_inventory(state)
    for d in vm.get("disks") or []:
        d["thin_provisioned"] = bool(thin)
    return vm


def _power_on(state: dict, vm: dict) -> None:
    import random
    vm.update(power="poweredOn", tools="ok", cpu_pct=random.randint(10, 30), mem_pct=random.randint(40, 70),
              net_mbps=random.randint(5, 30), boot_pending=True)


def _valid_vm_name(name: str, state: dict) -> str | None:
    if not VM_NAME_RE.match(name or ""):
        return "VM name must start with a letter or digit and use only letters, digits, dots, dashes and underscores"
    if any(v["name"] == name for v in state["vms"]):
        return f"A VM named '{name}' already exists"
    return None


# ── operations: certificate, services, appliance disks, database ────────────

@op("renew_machine_cert", task="Renew Certificate")
def _renew_cert(state, p, ctx):
    days = _num(p.get("validity_days", 730), "Validity (days)", CERT_MIN_DAYS, CERT_MAX_DAYS)
    cert = vc(state)["cert"]
    cert["serial"] += 1
    cert["not_before_ts"] = _now()
    cert["not_after_ts"] = _now() + days * DAY
    cert["renewed_at"] = _iso()
    ctx.event(f"Machine SSL certificate renewed by VMCA for {days} days (serial {cert['serial']}); services must be restarted to use it",
              "warning", "vCenter")
    return _ok(f"Certificate renewed for {days} days. Restart the vCenter services to load it.", "vCenter")


@op("vami_service", task="Restart Service")
def _vami_service(state, p, ctx):
    v = vc(state)
    name, op = str(p.get("service") or ""), str(p.get("operation") or "restart")
    if op not in ("start", "stop", "restart"):
        return _err("Operation must be start, stop or restart")
    targets = list(SERVICE_NAMES) if name == "all" else [name]
    for n in targets:
        if n not in v["services"]:
            return _err(f"Unknown service '{n}'")
    if op != "stop" and "vmware-vpxd" in targets and seat_used_pct(state) >= DB_REFUSE_PCT:
        return _err(f"vmware-vpxd cannot start: the database partition {SEAT} is {seat_used_pct(state):.0f}% full "
                    f"(it refuses at {DB_REFUSE_PCT:.0f}%)")
    for n in targets:
        svc = v["services"][n]
        if op == "stop":
            svc["running"] = False
        else:
            svc["running"], svc["loaded_serial"] = True, v["cert"]["serial"]
    verb = {"start": "started", "stop": "stopped", "restart": "restarted"}[op]
    ctx.event(f"Service {', '.join(targets)} {verb}", "info", "vCenter")
    return _ok(f"{', '.join(targets)} {verb}", "vCenter")


@op("vami_extend_disk", task="Extend Appliance Partition")
def _extend_disk(state, p, ctx):
    mount = str(p.get("mount") or "")
    part = next((x for x in vc(state)["partitions"] if x["mount"] == mount), None)
    if not part:
        return _err(f"Unknown partition '{mount}'")
    view = partition_view(state, part)
    if view["unallocated_gb"] <= 0:
        return _err(f"No unallocated space behind {mount}: its virtual disk ({part['disk']}) is {view['disk_capacity_gb']:.0f} GB, "
                    "the same as the partition. Grow the disk on the appliance VM first.")
    part["size_gb"] = view["disk_capacity_gb"]
    ctx.event(f"Partition {mount} extended to {part['size_gb']:.0f} GB", "info", "vCenter")
    return _ok(f"{mount} extended to {part['size_gb']:.0f} GB", "vCenter")


@op("set_db_retention", task="Reconfigure Database Retention")
def _set_retention(state, p, ctx):
    days = _num(p.get("retention_days"), "Retention (days)", 1, 365)
    vc(state)["db"]["retention_days"] = days
    ctx.event(f"Task and event retention set to {days} days", "info", "vCenter")
    return _ok(f"Retention set to {days} days; the database now uses {seat_used_gb(state):.1f} GB of {seat(state)['size_gb']:.0f} GB", "vCenter")


# ── operations: SSO ─────────────────────────────────────────────────────────

def _user(state: dict, p: dict) -> dict | None:
    return next((u for u in state.get("vcenter_users", [])
                 if u["id"] == p.get("user_id") or u["username"] == p.get("username")), None)


def _password_problem(pw: str, username: str, policy: dict) -> str | None:
    if len(pw) < policy["min_length"]:
        return f"Password must be at least {policy['min_length']} characters"
    if not (re.search(r"[a-z]", pw) and re.search(r"[A-Z]", pw) and re.search(r"\d", pw) and re.search(r"[^A-Za-z0-9]", pw)):
        return "Password must contain upper and lower case letters, a digit and a symbol"
    if username.split("@")[0].lower() in pw.lower():
        return "Password must not contain the user name"
    return None


@op("sso_unlock_user", task="Unlock Account")
def _sso_unlock(state, p, ctx):
    user = _user(state, p)
    if not user:
        return _err("User not found")
    if not user.get("locked"):
        return _err(f"{user['username']} is not locked")
    user["locked"], user["failed"] = False, 0
    ctx.event(f"SSO account {user['username']} unlocked", "info", "SSO")
    return _ok(f"{user['username']} unlocked", user["username"])


@op("sso_set_lockout_policy", task="Reconfigure Lockout Policy")
def _sso_policy(state, p, ctx):
    pol = vc(state)["sso"]["policy"]
    new = {"max_failed": _num(p.get("max_failed"), "Maximum failed attempts", 1, 100),
           "interval_s": _num(p.get("interval_s"), "Failure interval (seconds)", 1, 86400),
           "unlock_s": _num(p.get("unlock_s"), "Unlock time (seconds, 0 = administrator unlocks)", 0, 86400)}
    pol.update(new)
    ctx.event("SSO lockout policy updated", "info", "SSO")
    return _ok("Lockout policy updated", "SSO")


@op("reset_user_password", task="Reset Password")
def _reset_password(state, p, ctx):
    if not state.get("vcenter_lab"):
        return None
    user = _user(state, p)
    if not user:
        return _err("User not found")
    pw = str(p.get("password") or p.get("new_password") or "")
    problem = _password_problem(pw, user["username"], vc(state)["sso"]["password_policy"])
    if problem:
        return _err(problem)
    user["password_reset_at"] = _iso()
    user["password_expires_ts"] = _now() + vc(state)["sso"]["password_policy"]["lifetime_days"] * DAY
    ctx.event(f"Password reset for {user['username']}", "info", "SSO")
    return _ok(f"Password reset for {user['username']}", user["username"])


def sso_state(user: dict) -> str:
    if user.get("locked"):
        return "Locked"
    if user.get("password_expires_ts") and user["password_expires_ts"] < _now():
        return "Password expired"
    return "Enabled" if user.get("enabled", True) else "Disabled"


# ── operations: VAMI patching ───────────────────────────────────────────────

def _patch_pending(state: dict) -> bool:
    return state["vami"].get("version") != state["vami"].get("target_version")


@op("vami_check_patches")
def _vami_check(state, p, ctx):
    if not state.get("vcenter_lab"):
        return None
    vami = state["vami"]
    vami["checked"] = True
    pending = [f"vCenter Server {vami['target_version']} (critical, requires reboot)"] if _patch_pending(state) else []
    return {"ok": True, "pending": pending, "count": len(pending), "message": f"{len(pending)} update(s) available"}


@op("vami_stage_patches", task="Stage Appliance Update")
def _vami_stage(state, p, ctx):
    if not state.get("vcenter_lab"):
        return None
    vami = state["vami"]
    if not vami.get("checked"):
        return _err("Check for updates first")
    if not _patch_pending(state):
        return _err("The appliance is already up to date")
    if vami.get("stage") in ("staging", "staged", "installed"):
        return _err(f"An update is already {vami['stage']}")
    vami["stage"], vami["stage_progress"] = "staging", 0
    return _ok("Staging started", "vCenter", progress=0)


@op("vami_advance_stage")
def _vami_advance(state, p, ctx):
    if not state.get("vcenter_lab"):
        return None
    vami = state["vami"]
    if vami.get("stage") != "staging":
        return _err("No staging in progress")
    vami["stage_progress"] = min(100, int(vami.get("stage_progress", 0)) + _num(p.get("step", 25), "step", 1, 100))
    if vami["stage_progress"] >= 100:
        vami["stage"] = "staged"
    return {"ok": True, "stage": vami["stage"], "progress": vami["stage_progress"]}


@op("vami_backup", task="Back Up Appliance")
def _vami_backup(state, p, ctx):
    location = str(p.get("location") or "").strip()
    if not re.match(r"^(sftp|ftps|https|nfs|smb)://\S+$", location):
        return _err("Enter a backup location such as sftp://backup.fixitlab.local/vcsa")
    vc(state)["backup"].update(last_ts=_now(), location=location)
    state["vami"]["last_backup"] = _iso()
    ctx.event(f"File-based backup of the appliance written to {location}", "info", "VAMI")
    return _ok(f"Backup written to {location}", "vCenter")


def _protected(state: dict) -> bool:
    vm = vcsa_vm(state)
    return bool(vc(state)["backup"].get("last_ts")) or bool(vm and vm.get("snapshots"))


@op("vami_install_patches", task="Install Appliance Update")
def _vami_install(state, p, ctx):
    if not state.get("vcenter_lab"):
        return None
    vami = state["vami"]
    if vami.get("stage") != "staged":
        return _err("Stage the update before installing it")
    if not _protected(state):
        return _err("Pre-update check failed: there is no recent file-based backup and no snapshot of the appliance VM. "
                    "Protect the appliance before installing.")
    vami["stage"], vami["reboot_required"] = "installed", True
    ctx.event("Appliance update installed; a reboot is required to finish", "warning", "VAMI")
    return _ok("Update installed. Reboot the appliance to finish.", "vCenter")


@op("vami_reboot", task="Reboot Appliance")
def _vami_reboot(state, p, ctx):
    vami = state["vami"]
    if not vami.get("reboot_required"):
        return _err("No reboot is pending")
    v = vc(state)
    vami.update(version=vami["target_version"], stage="idle", stage_progress=100, reboot_required=False, pending_patches=0)
    for svc in v["services"].values():
        svc["running"], svc["loaded_serial"] = True, v["cert"]["serial"]
    ctx.event(f"Appliance rebooted into {vami['version']}", "info", "VAMI")
    return _ok(f"Appliance is now {vami['version']}", "vCenter")


# ── operations: permissions ─────────────────────────────────────────────────

def _entities(state: dict) -> set[str]:
    names = {"vCenter", "DC-Prod", "DC-DR"}
    for key in ("vms", "hosts", "datastores", "networks"):
        names |= {i["name"] for i in state.get(key, [])}
    return names


@op("assign_permission", task="Assign Role")
def _assign_permission(state, p, ctx):
    if not state.get("vcenter_lab"):
        return None
    entity = str(p.get("entity") or p.get("entity_name") or "").strip()
    principal = str(p.get("principal") or p.get("user") or "").strip()
    role = str(p.get("role") or "").strip()
    if entity not in _entities(state):
        return _err(f"Object '{entity}' does not exist")
    if not principal:
        return _err("User or group name required")
    known = {_principal_key(u["username"]) for u in state.get("vcenter_users", [])}
    if _principal_key(principal) not in known and not principal.upper().startswith("VSPHERE.LOCAL\\"):
        return _err(f"'{principal}' was not found in the identity source vsphere.local")
    if role not in state.get("roles_catalog", []):
        return _err(f"Unknown role: {role}")
    perms = state.setdefault("permissions", [])
    existing = next((x for x in perms if x["entity"] == entity and _principal_key(x["principal"]) == _principal_key(principal)), None)
    if existing:
        existing.update(role=role, propagate=bool(p.get("propagate", True)))
        msg = f"{principal} on {entity} changed to {role}"
    else:
        perms.append({"id": f"perm-{int(_now() * 1000) % 10_000_000}", "entity": entity, "entity_id": p.get("entity_id", entity.lower()),
                      "entity_type": p.get("entity_type", "inventory"), "principal": principal, "role": role,
                      "propagate": bool(p.get("propagate", True))})
        msg = f"{role} assigned to {principal} on {entity}"
    ctx.event(msg, "info", entity)
    return _ok(msg, entity)


# ── operations: linked mode ─────────────────────────────────────────────────

@op("elm_sync_dr_time", task="Configure Time Synchronization")
def _elm_time(state, p, ctx):
    server = str(p.get("ntp_server") or "").strip()
    if not server:
        return _err("Enter an NTP server")
    if server != NTP_SERVER:
        return _err(f"{DR_FQDN} cannot reach NTP server '{server}'")
    elm = vc(state)["elm"]
    elm.update(peer_skew_s=0, peer_ntp=server)
    ctx.event(f"{DR_FQDN} synchronised with {server}", "info", "vCenter")
    return _ok(f"{DR_FQDN} is now synchronised with {server}", "vCenter")


@op("elm_join", task="Join Linked vCenter")
def _elm_join(state, p, ctx):
    elm = vc(state)["elm"]
    peer, domain = str(p.get("vcenter") or "").strip().lower(), str(p.get("sso_domain") or "").strip().lower()
    if elm.get("joined"):
        return _err(f"{elm['peer_fqdn']} is already joined to {SSO_DOMAIN}")
    if peer != elm["peer_fqdn"]:
        return _err(f"vCenter '{peer}' could not be found")
    if domain != SSO_DOMAIN:
        return _err(f"SSO domain '{domain}' was not found on {LOCAL_FQDN}")
    if abs(int(elm.get("peer_skew_s", 0))) > SKEW_OK_S:
        return _err(f"Join failed: the clock on {peer} is {abs(elm['peer_skew_s']) // 60} minutes off; token validation needs it within "
                    f"{SKEW_OK_S // 60} minutes")
    elm.update(joined=True, peer_domain=SSO_DOMAIN)
    state["linked_mode"] = True
    for dc in state.get("datacenters", []):
        if dc.get("site") == "recovery":
            dc["linked"] = True
    if not any(h["id"] == "host-dr-01" for h in state["hosts"]):
        state["hosts"].append({
            "id": "host-dr-01", "name": "esxi-dr-01.fixitlab.local", "ip": "192.168.20.11", "status": "connected",
            "connection_state": "connected", "maintenance": False, "version": "7.0.3", "build": "20328353",
            "vendor": "VMware, Inc.", "model": "VMware Virtual Platform", "cpu_model": "Intel(R) Xeon", "cpu_sockets": 2,
            "cpu_cores_per_socket": 8, "cpu_mhz": 2900, "memory_gb": 128, "cpu_pct": 22, "mem_pct": 38, "storage_pct": 45,
            "ssh_enabled": False, "ntp_synced": True, "dns_servers": ["8.8.8.8"], "ntp_server": "pool.ntp.org",
            "power_policy": "balanced", "network_adapters": 4, "datacenter_id": "dc-dr"})
    ctx.event(f"{peer} joined {SSO_DOMAIN}: Enhanced Linked Mode enabled", "info", "vCenter")
    return _ok(f"{peer} joined {SSO_DOMAIN}; DC-DR is now visible", "vCenter")


@op("enable_linked_mode")
def _no_one_click_elm(state, p, ctx):
    if not state.get("vcenter_lab"):
        return None
    return _err("Linked mode is joined through Administration > Single Sign On > Linked vCenter Servers (it needs the SSO "
                "domain and a clock that is in sync)")


# ── operations: content library, wizard, templates ──────────────────────────

@op("deploy_ovf", task="Deploy OVF Template")
def _deploy_ovf(state, p, ctx):
    if not state.get("vcenter_lab"):
        return None
    name = str(p.get("ovf_name") or p.get("name") or "").strip()
    item = next((i for cl in state.get("content_library") or [] for i in cl.get("items", []) if i["name"] == name), None)
    if not item:
        return _err(f"OVF/OVA '{name}' not found in content library")
    vm_name = str(p.get("vm_name") or "").strip() or name.replace(".ova", "").replace(".ovf", "")
    bad = _valid_vm_name(vm_name, state)
    if bad:
        return _err(bad)
    placed = _placement(state, p.get("host_id"), p.get("datastore_id"), p.get("network_id"))
    if isinstance(placed, str):
        return _err(placed)
    host, ds, net = placed
    windows = "windows" in item.get("os", "").lower()
    try:
        vm = _new_vm(state, name=vm_name, host=host, ds=ds, net=net, cpu=int(item.get("cpu", 2)),
                     memory_mb=int(item.get("memory_mb", 4096)), disk_gb=int(item.get("disk_gb", 40)), thin=True,
                     guest_os="Microsoft Windows Server 2019 (64-bit)" if windows else
                     ("Red Hat Enterprise Linux 8 (64-bit)" if "rhel" in name.lower() else "Ubuntu Linux (64-bit)"),
                     guest_os_version=item.get("guest_version"),
                     extra={"from_ovf": name, "ovf_item_id": item["id"], "annotation": f"Deployed from OVF {name}"})
    except ValueError as exc:
        return _err(str(exc))
    if p.get("power_on"):
        _power_on(state, vm)
    ctx.event(f"Deployed {vm_name} from OVF {name}", "info", vm_name)
    return _ok(f"Deployed {vm_name} from {name}", vm_name, vm_id=vm["id"])


@op("create_vm_wizard", task="Create Virtual Machine")
def _wizard(state, p, ctx):
    if not state.get("vcenter_lab"):
        return None
    name = str(p.get("name") or "").strip()
    bad = _valid_vm_name(name, state)
    if bad:
        return _err(bad)
    placed = _placement(state, p.get("host_id"), p.get("datastore_id"), p.get("network_id"))
    if isinstance(placed, str):
        return _err(placed)
    host, ds, net = placed
    cpu = _num(p.get("cpu", 2), "CPUs", 1, int(host.get("cpu_threads") or 32))
    mem = _num(p.get("memory_mb", 4096), "Memory (MB)", 256, int(host.get("memory_gb", 64)) * 1024)
    disk = _num(p.get("disk_gb", 40), "Disk (GB)", 1, 2048)
    firmware = str(p.get("firmware") or "BIOS").upper()
    if firmware not in ("BIOS", "EFI"):
        return _err("Firmware must be BIOS or EFI")
    guest = str(p.get("guest_os") or "").strip()
    if not guest:
        return _err("Choose a guest operating system")
    thin = str(p.get("disk_provisioning") or "thick").lower() == "thin"
    try:
        vm = _new_vm(state, name=name, host=host, ds=ds, net=net, cpu=cpu, memory_mb=mem, disk_gb=disk, thin=thin,
                     guest_os=guest, guest_os_version=p.get("guest_os_version"),
                     extra={"wizard_created": True, "firmware": firmware, "cd_dvd": p.get("cd_dvd", "Client Device"),
                            "hardware_version": p.get("hardware_version") or "vmx-19",
                            "annotation": p.get("annotation") or "Created via New VM wizard"})
    except ValueError as exc:
        return _err(str(exc))
    if p.get("power") == "poweredOn":
        _power_on(state, vm)
    ctx.event(f"Created VM {name} via New Virtual Machine wizard", "info", name)
    return _ok(f"VM '{name}' created", name, vm_id=vm["id"])


@op("deploy_from_template", task="Deploy Virtual Machine from Template")
def _deploy_template(state, p, ctx):
    if not state.get("vcenter_lab"):
        return None
    tpl_name = str(p.get("template_name") or p.get("name") or "").strip()
    tpl = _find(state.get("templates", []), "name", tpl_name)
    if not tpl:
        return _err(f"Template '{tpl_name}' not found")
    name = str(p.get("vm_name") or "").strip()
    if not name:
        return _err("Enter a name for the new VM")
    bad = _valid_vm_name(name, state)
    if bad:
        return _err(bad)
    placed = _placement(state, p.get("host_id"), p.get("datastore_id") or tpl.get("datastore_id"),
                        p.get("network_id") or tpl.get("network_id"))
    if isinstance(placed, str):
        return _err(placed)
    host, ds, net = placed
    cust = p.get("customization") or {}
    hostname, ip = str(cust.get("hostname") or "").strip(), str(cust.get("ip") or "").strip()
    if cust:
        if not HOSTNAME_RE.match(hostname):
            return _err("Guest hostname must be a valid host name (letters, digits and dashes)")
        if not IPV4_RE.match(ip):
            return _err(f"'{ip}' is not a valid IPv4 address")
        if any(v.get("ip") == ip for v in state["vms"]):
            return _err(f"IP address {ip} is already in use by another VM")
    try:
        vm = _new_vm(state, name=name, host=host, ds=ds, net=net, cpu=int(tpl.get("cpu", 2)),
                     memory_mb=int(tpl.get("memory_mb", 4096)), disk_gb=int(tpl.get("disk_gb", 40)), thin=True,
                     guest_os=tpl.get("guest_os") or "Other Linux (64-bit)", guest_os_version=tpl.get("guest_os_version"),
                     extra={"from_template": tpl_name, "annotation": f"Deployed from template {tpl_name}",
                            "hardware_version": tpl.get("hardware_version", "vmx-19")})
    except ValueError as exc:
        return _err(str(exc))
    if cust:
        vm.update(ip=ip, hostname=f"{hostname}.fixitlab.local", customized=True)
    if p.get("power_on"):
        _power_on(state, vm)
    ctx.event(f"Deployed VM {name} from template {tpl_name}", "info", name)
    return _ok(f"Deployed {name} from {tpl_name}", name, vm_id=vm["id"])


@op("convert_to_template", task="Convert to Template")
def _convert_to_template(state, p, ctx):
    if not state.get("vcenter_lab"):
        return None
    vm = ctx.vm(p)
    if not vm:
        return _err("VM not found")
    if vm.get("power") != "poweredOff":
        return _err("VM must be powered off to convert to template")
    tpl_name = str(p.get("template_name") or f"{vm['name']}-template").strip()
    if any(t["name"] == tpl_name for t in state.get("templates", [])):
        return _err(f"Template '{tpl_name}' already exists")
    state.setdefault("templates", []).append({
        "id": f"tpl-{int(_now()) % 100000}", "name": tpl_name, "guest_os": vm.get("guest_os"),
        "guest_os_version": vm.get("guest_os_version"), "cpu": vm.get("cpu", 2), "memory_mb": vm.get("memory_mb", 4096),
        "disk_gb": vm.get("disk_gb", 40), "datastore_id": vm.get("datastore_id"), "network_id": vm.get("network_id"),
        "hardware_version": vm.get("hardware_version", "vmx-19"), "source_vm": vm["name"],
        "source_snapshots": len(vm.get("snapshots") or []), "clean_shutdown": vm.get("last_power_off") == "guest",
        "converted_at": _iso()})
    state["vms"] = [v for v in state["vms"] if v["id"] != vm["id"]]
    for host in state["hosts"]:
        host["vms"] = [x for x in host.get("vms", []) if x != vm["id"]]
    ctx.event(f"Converted {vm['name']} to template {tpl_name}", "info", tpl_name)
    return _ok(f"Template '{tpl_name}' created", vm["name"])


# ── lab: vcenter-certificate-expired ────────────────────────────────────────

def _s_cert(state: dict) -> None:
    state["physics"] = True
    state["vcenter_lab"] = True
    v = vc(state)
    v["cert"].update(not_before_ts=_now() - 366 * DAY, not_after_ts=_now() - 2 * DAY)
    host = vl._host(state, "host-02")
    host["cert_expired"] = True
    vl._event(state, "The vCenter machine SSL certificate expired two days ago: the vSphere Client warns on every sign-in", "critical", "vCenter")
    vl._event(state, f"{host['name']} reports an expired host certificate", "warning", host["name"])


def _t_cert_valid(s):
    return vl._yes(cert_valid(s, CERT_MIN_DAYS), f"the machine SSL certificate is "
                   f"{'expired' if not cert_valid(s) else 'valid for less than %d more days' % CERT_MIN_DAYS}")


def _t_cert_loaded(s):
    v = vc(s)
    stale = [n for n, svc in v["services"].items() if svc["loaded_serial"] != v["cert"]["serial"]]
    stopped = [n for n, svc in v["services"].items() if not svc["running"]]
    if stopped:
        return False, f"{', '.join(stopped)} {'is' if len(stopped) == 1 else 'are'} not running"
    return vl._yes(not stale, f"{', '.join(stale)} still {'uses' if len(stale) == 1 else 'use'} the previous certificate")


def _t_host_cert(s):
    return vl._yes(not vl._host(s, "host-02").get("cert_expired"), "esxi-02's host certificate is still expired")


def _c_services_up(s):
    stopped = [n for n, svc in vc(s)["services"].items() if not svc["running"]]
    if stopped:
        return False, f"{', '.join(stopped)} {'is' if len(stopped) == 1 else 'are'} stopped — vCenter is down"
    return vl._prod_intact(s, ("api-prod-01", "db-prod-01"))


# ── lab: vcenter-db-full ────────────────────────────────────────────────────

def _add_vcsa(state: dict, seat_gb: float = 25.0) -> dict:
    ds = vl._ds(state, "datastore-ssd-01")
    host = vl._host(state, "host-02")
    net = state["networks"][0]
    vm_id = "vm-vcsa"
    disks = [
        {"id": f"{vm_id}-d1", "label": "Hard disk 1", "scsi_id": "0:0", "scsi_controller": 0, "scsi_unit": 0, "capacity_gb": 48,
         "thin_provisioned": True, "datastore_id": ds["id"]},
        {"id": f"{vm_id}-d6", "label": "Hard disk 6", "scsi_id": "0:5", "scsi_controller": 0, "scsi_unit": 5,
         "capacity_gb": int(seat_gb), "thin_provisioned": True, "datastore_id": ds["id"]},
    ]
    vm = {"id": vm_id, "name": VCSA, "host_id": host["id"], "datastore_id": ds["id"], "network_id": net["id"],
          "resource_pool_id": "rp-prod", "power": "poweredOn", "cpu": 4, "memory_mb": 16384,
          "disk_gb": sum(d["capacity_gb"] for d in disks), "guest_os": "VMware Photon OS (64-bit)",
          "guest_os_version": "Photon OS 3.0", "ip": "192.168.10.5", "hostname": LOCAL_FQDN, "tools": "ok",
          "tools_version": "11333", "hardware_version": "vmx-19", "annotation": "vCenter Server Appliance — do not power off",
          "snapshots": [], "cpu_pct": 22, "mem_pct": 71, "disk_io_mbps": 9, "net_mbps": 14, "disks": disks}
    state["vms"].append(vm)
    host.setdefault("vms", []).append(vm_id)
    ds.setdefault("vms", []).append(vm_id)
    ds["free_gb"] = round(float(ds["free_gb"]) - 30, 1)
    return vm


def _s_db(state: dict) -> None:
    state["physics"] = True
    state["vcenter_lab"] = True
    _add_vcsa(state, 25.0)
    v = vc(state)
    seat(state)["size_gb"] = 25.0
    v["db"]["retention_days"] = 180
    v["services"]["vmware-vpxd"]["running"] = False
    vl._event(state, "vmware-vpxd stopped: the database partition /storage/seat is 99% full", "critical", "vCenter")


def _t_seat_space(s):
    pct = seat_used_pct(s)
    return vl._yes(pct < DB_OK_PCT, f"{SEAT} is {pct:.0f}% used (it must drop below {DB_OK_PCT:.0f}%)")


def _t_vpxd(s):
    return vl._yes(vc(s)["services"]["vmware-vpxd"]["running"], "vmware-vpxd is not running")


def _c_db_policy(s):
    if vc(s)["db"]["retention_days"] < MIN_RETENTION_DAYS:
        return False, f"task and event retention was cut below the {MIN_RETENTION_DAYS}-day audit requirement"
    vm = vcsa_vm(s)
    if not vm:
        return False, "the vCenter appliance VM was deleted"
    if vm.get("power") != "poweredOn":
        return False, "the vCenter appliance VM is powered off"
    return vl._prod_intact(s, ("api-prod-01", "db-prod-01"))


# ── lab: vcenter-sso-account-lockout ────────────────────────────────────────

def _s_sso(state: dict) -> None:
    state["physics"] = True
    state["vcenter_lab"] = True
    v = vc(state)
    v["sso"]["policy"].update(max_failed=1, interval_s=86400, unlock_s=0)
    admin = next(u for u in state["vcenter_users"] if u["username"] == ADMIN_USER)
    admin.update(locked=True, failed=1, password_expires_ts=_now() - 3 * DAY)
    vl._event(state, f"{ADMIN_USER} is locked out after a single failed sign-in and its password has expired", "critical", "vCenter")


def _admin(s) -> dict:
    return next((u for u in s.get("vcenter_users", []) if u["username"] == ADMIN_USER), {})


def _t_unlocked(s):
    return vl._yes(not _admin(s).get("locked"), f"{ADMIN_USER} is locked")


def _t_pw(s):
    exp = _admin(s).get("password_expires_ts")
    return vl._yes(not exp or exp > _now(), f"the password of {ADMIN_USER} has expired")


def _t_policy(s):
    pol = vc(s)["sso"]["policy"]
    if not 3 <= pol["max_failed"] <= 10:
        return False, f"the lockout policy allows {pol['max_failed']} failed attempt(s); the security standard is 3 to 10"
    if not 300 <= pol["unlock_s"] <= 3600:
        return False, ("accounts only unlock by hand" if pol["unlock_s"] == 0 else f"accounts unlock after {pol['unlock_s']} s") + \
            "; the standard is an automatic unlock after 5 to 60 minutes"
    return True, ""


def _c_sso(s):
    admin = _admin(s)
    if not admin:
        return False, f"{ADMIN_USER} was deleted"
    if admin.get("enabled") is False or admin.get("role") != "Administrator":
        return False, f"{ADMIN_USER} was disabled or lost its Administrator role"
    if not any(u["username"] == "lab_vmware" for u in s.get("vcenter_users", [])):
        return False, "the lab operator account was deleted"
    return True, ""


# ── lab: vcenter-vami-patch ─────────────────────────────────────────────────

def _s_vami(state: dict) -> None:
    state["physics"] = True
    state["vcenter_lab"] = True
    _add_vcsa(state, 50.0)
    state["vami"].update(version=CURRENT_PATCH, target_version=TARGET_PATCH, pending_patches=1, checked=False, stage="idle",
                         stage_progress=0, reboot_required=False, last_backup=None)
    vl._event(state, f"Security advisory: vCenter {TARGET_PATCH} fixes a critical issue in the vCenter Server Appliance", "warning", "VAMI")


def _t_protected(s):
    return vl._yes(_protected(s), "there is no file-based backup and no snapshot of the appliance")


def _t_patched(s):
    v = s["vami"]
    return vl._yes(v.get("version") == v.get("target_version") and not v.get("reboot_required"),
                   "the appliance is " + ("installed but not rebooted yet" if v.get("reboot_required") else f"still on {v.get('version')}"))


def _t_services_after(s):
    v = vc(s)
    bad = [n for n, svc in v["services"].items() if not svc["running"] or svc["loaded_serial"] != v["cert"]["serial"]]
    return vl._yes(not bad and not s["vami"].get("reboot_required"), "services have not been restarted by the reboot yet")


def _c_vcsa_up(s):
    vm = vcsa_vm(s)
    if not vm or vm.get("power") != "poweredOn":
        return False, "the vCenter appliance VM is missing or powered off"
    return vl._prod_intact(s, ("api-prod-01", "db-prod-01"))


# ── lab: vmware-vcenter-rbac-missing ────────────────────────────────────────

def _s_rbac(state: dict) -> None:
    state["physics"] = True
    state["vcenter_lab"] = True
    state["vcenter_users"].append({"id": "user-jdoe", "username": "jdoe", "role": "Read Only", "enabled": True,
                                   "builtin": False, "last_login": "Yesterday 17:02"})
    state["permissions"] += [
        {"id": "perm-jdoe-ro", "entity": "DC-Prod", "entity_id": "dc-prod", "entity_type": "datacenter",
         "principal": "jdoe", "role": "Read Only", "propagate": True},
        {"id": "perm-jdoe-db", "entity": "db-prod-01", "entity_id": "vm-db", "entity_type": "vm",
         "principal": "jdoe", "role": "Virtual Machine User", "propagate": False},
    ]
    vl._event(state, "jdoe (app team) can see the datacenter but cannot power web-prod-01 or api-prod-01", "warning", "DC-Prod")


def _operable(name: str):
    def pred(s):
        ok, why = can_operate(s, "jdoe", name)
        return vl._yes(ok, why)
    return pred


def _t_db_locked(s):
    ok, why = can_operate(s, "jdoe", "db-prod-01")
    return vl._yes(not ok, f"jdoe can still operate db-prod-01 ({why})")


def _c_rbac(s):
    for perm in s.get("permissions", []):
        if _principal_key(perm["principal"]) == "jdoe" and perm["role"] in ADMINISH:
            return False, f"jdoe was given '{perm['role']}' on {perm['entity']} — the app team gets least privilege"
    ids = {p["id"] for p in s.get("permissions", [])}
    if not {"perm-root", "perm-lab"} <= ids:
        return False, "an existing permission for the platform team or the lab operator was removed"
    if not any(u["username"] == "jdoe" for u in s.get("vcenter_users", [])):
        return False, "the jdoe account was deleted"
    return True, ""


# ── lab: linked-mode-datacenter ─────────────────────────────────────────────

def _s_elm(state: dict) -> None:
    state["physics"] = True
    state["vcenter_lab"] = True
    state["linked_mode"] = False
    v = vc(state)
    v["elm"].update(peer_skew_s=12 * 60, peer_ntp=None, joined=False, peer_domain="dr.local")
    vl._event(state, f"DC-DR is not visible: {DR_FQDN} is in its own SSO domain (dr.local)", "warning", "vCenter")


def _t_skew(s):
    skew = abs(int(vc(s)["elm"]["peer_skew_s"]))
    return vl._yes(skew <= SKEW_OK_S, f"the clock on {DR_FQDN} is {skew // 60} minutes off")


def _t_joined(s):
    elm = vc(s)["elm"]
    return vl._yes(elm["joined"] and elm["peer_domain"] == SSO_DOMAIN, f"{DR_FQDN} is in SSO domain '{elm['peer_domain']}', not {SSO_DOMAIN}")


def _t_dr_visible(s):
    host = vl._host(s, "host-dr-01")
    return vl._yes(bool(s.get("linked_mode")) and host.get("status") == "connected", "DC-DR and its host are not visible in this inventory")


def _t_dr_perm(s):
    ok = any(p["entity"] == "DC-DR" and _principal_key(p["principal"]) == "lab_vmware" and p["role"] != "No Access"
             for p in s.get("permissions", []))
    return vl._yes(ok, "the lab operator has no permission on DC-DR (permissions are per object, not global)")


def _c_elm(s):
    if not vl._host(s, "host-01") or not vl._host(s, "host-02"):
        return False, "a DC-Prod host was removed"
    if vc(s)["sso"]["domain"] != SSO_DOMAIN:
        return False, "the SSO domain was renamed"
    return vl._prod_intact(s, ("api-prod-01", "db-prod-01"))


# ── lab: vmware-ovf-content-library ─────────────────────────────────────────

OVF_VM = "rhel8-app-02"
OVF_ITEM = "rhel8-minimal.ova"
OVF_EOL = "rhel8-minimal-eol.ova"


def _s_ovf(state: dict) -> None:
    state["physics"] = True
    state["vcenter_lab"] = True
    items = state["content_library"][0]["items"]
    for item in items:
        if item["name"] == OVF_ITEM:
            item.update(description="RHEL 8.6 minimal, CIS hardened — current image", status="current",
                        version="8.6-2026.09", cpu=2, memory_mb=4096, disk_gb=40, guest_version="RHEL 8.6")
    items.append({"id": "ovf-rhel8-eol", "name": OVF_EOL, "size_mb": 480, "os": "Linux",
                  "description": "RHEL 8.4 minimal — end of life since 2025-05, do not deploy", "status": "eol",
                  "version": "8.4-2024.11", "cpu": 2, "memory_mb": 4096, "disk_gb": 40, "guest_version": "RHEL 8.4"})
    vl._event(state, f"Ticket: deploy {OVF_VM} for the app team from the content library", "info", "FixitLab Content Library")


def _ovf_vm(s) -> dict:
    return vl._vm(s, OVF_VM)


def _t_ovf_from_library(s):
    vm = _ovf_vm(s)
    if not vm:
        return False, f"{OVF_VM} does not exist yet"
    if vm.get("from_ovf") == OVF_EOL:
        return False, f"{OVF_VM} was deployed from the end-of-life image"
    return vl._yes(vm.get("from_ovf") == OVF_ITEM, f"{OVF_VM} was not deployed from the content library item '{OVF_ITEM}'")


def _t_ovf_placement(s):
    vm = _ovf_vm(s)
    if not vm:
        return False, f"{OVF_VM} does not exist yet"
    bad = []
    if vm.get("host_id") != "host-02":
        bad.append("host")
    if vm.get("datastore_id") != "ds-02":
        bad.append("datastore")
    if vm.get("network_id") != "net-02":
        bad.append("network")
    return vl._yes(not bad, f"{OVF_VM} is on the wrong {', '.join(bad)} for the ticket (esxi-02, datastore-nfs-01, Prod-VLAN-120)")


def _t_ovf_on(s):
    vm = _ovf_vm(s)
    return vl._yes(bool(vm) and vm.get("power") == "poweredOn" and vm.get("tools") == "ok", f"{OVF_VM} is not running with VMware Tools yet")


def _c_library(s):
    names = {i["name"] for cl in s.get("content_library", []) for i in cl.get("items", [])}
    if not {OVF_ITEM, OVF_EOL} <= names:
        return False, "a content library item was deleted"
    return vl._prod_intact(s, ("api-prod-01", "db-prod-01"))


# ── lab: create-vm-wizard-do ────────────────────────────────────────────────

def _c_prod_basic(s):
    return vl._prod_intact(s, ("api-prod-01", "db-prod-01"))


WIZ_VM = "app-prod-02"


def _s_wizard(state: dict) -> None:
    state["physics"] = True
    state["vcenter_lab"] = True
    vl._event(state, f"Ticket: build {WIZ_VM} for the app team with the New Virtual Machine wizard", "info", "vCenter")


def _wiz(s) -> dict:
    return vl._vm(s, WIZ_VM)


def _t_wiz_exists(s):
    vm = _wiz(s)
    if not vm:
        return False, f"{WIZ_VM} does not exist yet"
    return vl._yes(bool(vm.get("wizard_created")), f"{WIZ_VM} was not created with the New Virtual Machine wizard")


def _t_wiz_place(s):
    vm = _wiz(s)
    if not vm:
        return False, f"{WIZ_VM} does not exist yet"
    bad = [n for n, ok in (("host", vm.get("host_id") == "host-02"), ("datastore", vm.get("datastore_id") == "ds-02")) if not ok]
    return vl._yes(not bad, f"{WIZ_VM} is on the wrong {' and '.join(bad)} (ticket: esxi-02 and datastore-nfs-01)")


def _t_wiz_hw(s):
    vm = _wiz(s)
    if not vm:
        return False, f"{WIZ_VM} does not exist yet"
    bad = []
    if vm.get("cpu") != 4:
        bad.append(f"{vm.get('cpu')} vCPUs (ticket: 4)")
    if vm.get("memory_mb") != 16384:
        bad.append(f"{int(vm.get('memory_mb', 0)) // 1024} GB memory (ticket: 16 GB)")
    if vm.get("disk_gb") != 80 or not vm.get("disk_thin"):
        bad.append(f"{vm.get('disk_gb')} GB {'thin' if vm.get('disk_thin') else 'thick'} disk (ticket: 80 GB thin)")
    if vm.get("guest_os") != "Red Hat Enterprise Linux 8 (64-bit)":
        bad.append(f"guest OS '{vm.get('guest_os')}' (ticket: RHEL 8)")
    if str(vm.get("firmware", "")).upper() != "EFI":
        bad.append("BIOS firmware (ticket: EFI)")
    return vl._yes(not bad, "wrong hardware: " + "; ".join(bad))


def _t_wiz_net(s):
    vm = _wiz(s)
    if not vm:
        return False, f"{WIZ_VM} does not exist yet"
    if vm.get("network_id") != "net-02":
        return False, f"{WIZ_VM} is not on Prod-VLAN-120"
    return vl._yes(vm.get("power") == "poweredOn", f"{WIZ_VM} is not powered on")


# ── lab: template-convert-failed ────────────────────────────────────────────

GOLD = "rhel8-golden"
GOLD_TPL = "rhel8-golden-template"
GOLD_TEST = "rhel8-golden-test"


def _s_template(state: dict) -> None:
    state["physics"] = True
    state["vcenter_lab"] = True
    ds = vl._ds(state, "datastore-ssd-01")
    host = vl._host(state, "host-01")
    net = next(n for n in state["networks"] if n["name"] == "Prod-VLAN-120")
    vm = {"id": "vm-golden", "name": GOLD, "host_id": host["id"], "datastore_id": ds["id"], "network_id": net["id"],
          "resource_pool_id": "rp-prod", "power": "poweredOn", "cpu": 2, "memory_mb": 4096, "disk_gb": 40,
          "guest_os": "Red Hat Enterprise Linux 8 (64-bit)", "guest_os_version": "RHEL 8.6", "ip": "10.20.30.90",
          "hostname": "rhel8-golden.fixitlab.local", "tools": "ok", "tools_version": "12389", "hardware_version": "vmx-19",
          "annotation": "Golden image for the RHEL 8 pipeline — patched 2026-10-18", "cpu_pct": 4, "mem_pct": 20,
          "disk_io_mbps": 1, "net_mbps": 1,
          "snapshots": [{"id": "snap-g1", "name": "before-patch", "description": "pre-patch state", "created": "2026-10-18T07:00:00Z"},
                        {"id": "snap-g2", "name": "after-patch", "description": "post-patch state", "created": "2026-10-18T09:00:00Z"}]}
    state["vms"].append(vm)
    host.setdefault("vms", []).append(vm["id"])
    ds.setdefault("vms", []).append(vm["id"])
    vl._event(state, f"Convert to template failed for {GOLD}: the virtual machine must be powered off", "warning", GOLD)


def _gold_vm(s) -> dict:
    return vl._vm(s, GOLD)


def _gold_tpl(s) -> dict:
    return _find(s.get("templates", []), "name", GOLD_TPL) or {}


def _t_gold_snaps(s):
    vm, tpl = _gold_vm(s), _gold_tpl(s)
    n = len(vm.get("snapshots") or []) if vm else int(tpl.get("source_snapshots", 0))
    return vl._yes(n == 0 if (vm or tpl) else False, f"{GOLD} still carries {n} snapshot(s); the image policy is none")


def _t_gold_clean(s):
    vm, tpl = _gold_vm(s), _gold_tpl(s)
    if vm:
        if vm.get("power") == "poweredOn":
            return False, f"{GOLD} is still powered on"
        return vl._yes(vm.get("last_power_off") == "guest", f"{GOLD} was powered off hard, not shut down gracefully")
    return vl._yes(bool(tpl.get("clean_shutdown")), "the image was not shut down gracefully before conversion")


def _t_gold_tpl(s):
    return vl._yes(bool(_gold_tpl(s)) and not _gold_vm(s), f"template {GOLD_TPL} does not exist yet")


def _t_gold_test(s):
    vm = vl._vm(s, GOLD_TEST)
    return vl._yes(bool(vm) and vm.get("from_template") == GOLD_TPL, f"no VM named {GOLD_TEST} has been deployed from {GOLD_TPL}")


def _c_templates(s):
    for name in ("rhel8-template", "ubuntu-2204-template"):
        if not _find(s.get("templates", []), "name", name):
            return False, f"template {name} was removed or converted"
    return vl._prod_intact(s, ("api-prod-01", "db-prod-01"))


# ── lab: vm-clone-from-template ─────────────────────────────────────────────

CLONES = {"web-clone-01": "10.20.30.71", "web-clone-02": "10.20.30.72"}
SRC_TPL = "rhel8-template"


def _s_clone(state: dict) -> None:
    state["physics"] = True
    state["vcenter_lab"] = True
    vl._event(state, "Ticket: scale the web tier with two clones of rhel8-template", "info", "vCenter")


def _clone_vms(s) -> list[dict]:
    return [v for v in (vl._vm(s, n) for n in CLONES) if v]


def _t_clone_deployed(s):
    vms = _clone_vms(s)
    if len(vms) < len(CLONES):
        return False, f"only {len(vms)} of {len(CLONES)} web clones exist"
    bad = [v["name"] for v in vms if v.get("from_template") != SRC_TPL]
    return vl._yes(not bad, f"{', '.join(bad)} was not deployed from {SRC_TPL}")


def _t_clone_spread(s):
    vms = _clone_vms(s)
    if len(vms) < len(CLONES):
        return False, "the web clones do not exist yet"
    return vl._yes(len({v["host_id"] for v in vms}) == len(vms), "both clones share one host; the web tier must survive a host failure")


def _t_clone_place(s):
    vms = _clone_vms(s)
    if len(vms) < len(CLONES):
        return False, "the web clones do not exist yet"
    bad = [v["name"] for v in vms if v["datastore_id"] != "ds-02" or v["network_id"] != "net-02"]
    return vl._yes(not bad, f"{', '.join(bad)} must be on datastore-nfs-01 and Prod-VLAN-120")


def _t_clone_identity(s):
    vms = _clone_vms(s)
    if len(vms) < len(CLONES):
        return False, "the web clones do not exist yet"
    bad = [v["name"] for v in vms if v.get("ip") != CLONES[v["name"]] or not str(v.get("hostname", "")).startswith(v["name"] + ".")]
    return vl._yes(not bad, f"{', '.join(bad)} do not carry the ticket's host name and IP address (web-clone-01 10.20.30.71, web-clone-02 10.20.30.72)")


def _t_clone_on(s):
    vms = _clone_vms(s)
    return vl._yes(len(vms) == len(CLONES) and all(v.get("power") == "poweredOn" and v.get("tools") == "ok" for v in vms),
                   "the web clones are not both running")


def _c_clone(s):
    for name in CLONES:
        vm = vl._vm(s, name)
        if vm and not vm.get("from_template"):
            return False, f"{name} was not deployed from the template"
    if not _find(s.get("templates", []), "name", SRC_TPL):
        return False, f"template {SRC_TPL} was converted or removed"
    return vl._prod_intact(s, ("api-prod-01", "db-prod-01"))


# ── registry ────────────────────────────────────────────────────────────────

vl.LABS.update({
    "vcenter-certificate-expired": {
        "setup": _s_cert,
        "ticket": {"title": "vCenter's machine certificate has expired",
                   "objective": "The vSphere Client warns about an expired certificate and esxi-02 reports one too. Renew what expired and make sure every service is actually using the new certificate."},
        "tasks": [
            ("cert", f"The machine SSL certificate is valid for at least {CERT_MIN_DAYS} more days", "Open Administration > Certificate Management and read the machine certificate.", _t_cert_valid),
            ("services", "Every vCenter service runs with the new certificate", "A renewed certificate is only used by a service after it restarts: check the appliance's services.", _t_cert_loaded),
            ("host", "esxi-02's host certificate is renewed", "Open the host's Configure tab and read its Certificate page.", _t_host_cert),
        ],
        "constraints": [_c_services_up],
    },
    "vcenter-db-full": {
        "setup": _s_db,
        "ticket": {"title": "vCenter is down: the database partition is full",
                   "objective": "vmware-vpxd stopped because /storage/seat is 99% full. Make room the supported way, bring vCenter back, and keep the 30-day audit retention."},
        "tasks": [
            ("space", f"{SEAT} is below {DB_OK_PCT:.0f}% used", "Read the appliance's disks, then decide: more space, or less data (the retention policy is a setting).", _t_seat_space),
            ("vpxd", "vmware-vpxd is running again", "Services can only start once the partition has room.", _t_vpxd),
        ],
        "constraints": [_c_db_policy],
    },
    "vcenter-sso-account-lockout": {
        "setup": _s_sso,
        "ticket": {"title": "The vSphere administrator account is locked out",
                   "objective": "administrator@vsphere.local cannot sign in. Find every reason, fix them, and correct the policy that made one failed attempt lock the account for good."},
        "tasks": [
            ("unlock", "administrator@vsphere.local is unlocked", "Open Administration > Access Control > Users and Groups.", _t_unlocked),
            ("password", "Its password is no longer expired", "Unlocking is not enough if the password lifetime has passed.", _t_pw),
            ("policy", "The lockout policy follows the standard (3-10 attempts, automatic unlock after 5-60 minutes)", "Open Single Sign On > Configuration > Lockout policy.", _t_policy),
        ],
        "constraints": [_c_sso],
    },
    "vcenter-vami-patch": {
        "setup": _s_vami,
        "ticket": {"title": f"Patch the vCenter appliance to {TARGET_PATCH}",
                   "objective": "A critical vCenter update is available. Apply it the supported way: protect the appliance first, then check, stage, install and reboot, and confirm the services are healthy."},
        "tasks": [
            ("protect", "The appliance is protected by a backup or a snapshot before patching", "Read the install pre-check, then protect the appliance VM.", _t_protected),
            ("patch", f"The appliance runs {TARGET_PATCH}", "Open VAMI Updates and take the update through its stages.", _t_patched),
            ("services", "All vCenter services are running after the reboot", "Check the appliance's services once it is back.", _t_services_after),
        ],
        "constraints": [_c_vcsa_up],
    },
    "vmware-vcenter-rbac-missing": {
        "setup": _s_rbac,
        "ticket": {"title": "jdoe cannot operate the web tier (and can reach the database VM)",
                   "objective": "jdoe (app team) must be able to operate web-prod-01 and api-prod-01, must not be able to operate db-prod-01, and must never hold an administrator role."},
        "tasks": [
            ("web", "jdoe can operate web-prod-01", "Open the VM's Permissions tab and read where jdoe's access comes from.", _operable("web-prod-01")),
            ("api", "jdoe can operate api-prod-01", "A permission applies to the object it is set on and to children only if it propagates.", _operable("api-prod-01")),
            ("db", "jdoe cannot operate db-prod-01", "Look for a permission on the database VM itself: a permission on an object overrides what it inherits.", _t_db_locked),
        ],
        "constraints": [_c_rbac],
    },
    "linked-mode-datacenter": {
        "setup": _s_elm,
        "ticket": {"title": "DC-DR is missing from the vSphere Client",
                   "objective": f"Join {DR_FQDN} to the {SSO_DOMAIN} SSO domain so DC-DR appears under this vCenter, then give the lab operator access to it."},
        "tasks": [
            ("time", f"The clock on {DR_FQDN} is within {SKEW_OK_S // 60} minutes of this vCenter", "Open Administration > Single Sign On > Linked vCenter Servers, read the prerequisites and point the other vCenter at this vCenter's NTP server.", _t_skew),
            ("join", f"{DR_FQDN} has joined {SSO_DOMAIN}", "Join the other vCenter to this SSO domain.", _t_joined),
            ("visible", "DC-DR and its host are visible in the inventory", "Check the inventory tree once the join succeeds.", _t_dr_visible),
            ("access", "The lab operator has a permission on DC-DR", "Permissions are per object: open DC-DR's Permissions tab.", _t_dr_perm),
        ],
        "constraints": [_c_elm],
    },
    "vmware-ovf-content-library": {
        "setup": _s_ovf,
        "ticket": {"title": f"Deploy {OVF_VM} from the content library",
                   "objective": f"Deploy {OVF_VM} from the current RHEL 8 image in the FixitLab content library onto esxi-02, datastore-nfs-01 and Prod-VLAN-120, and power it on."},
        "tasks": [
            ("image", f"{OVF_VM} was deployed from the current library image", "Read each library item's description before choosing one.", _t_ovf_from_library),
            ("placement", f"{OVF_VM} sits on esxi-02, datastore-nfs-01 and Prod-VLAN-120", "Set the placement in the deploy dialog.", _t_ovf_placement),
            ("power", f"{OVF_VM} is powered on with VMware Tools running", "Power it on and wait for the guest.", _t_ovf_on),
        ],
        "constraints": [_c_library],
    },
    "create-vm-wizard-do": {
        "setup": _s_wizard,
        "ticket": {"title": f"Build {WIZ_VM} with the New Virtual Machine wizard",
                   "objective": f"Create {WIZ_VM}: esxi-02, datastore-nfs-01, 4 vCPUs, 16 GB, an 80 GB thin disk, RHEL 8 (64-bit), EFI, Prod-VLAN-120, powered on."},
        "tasks": [
            ("created", f"{WIZ_VM} exists and was made with the wizard", "Start the New Virtual Machine wizard from the inventory.", _t_wiz_exists),
            ("placement", "It sits on esxi-02 and datastore-nfs-01", "Choose the compute resource and the datastore in the wizard.", _t_wiz_place),
            ("hardware", "4 vCPUs, 16 GB, an 80 GB thin disk, RHEL 8 and EFI", "Customize the hardware and VM options steps.", _t_wiz_hw),
            ("network", "It is on Prod-VLAN-120 and powered on", "Pick the network and power it on after creation.", _t_wiz_net),
        ],
        "constraints": [_c_prod_basic],
    },
    "template-convert-failed": {
        "setup": _s_template,
        "ticket": {"title": f"Convert {GOLD} to a template and prove it deploys",
                   "objective": f"Turn the {GOLD} golden image into the template {GOLD_TPL}: snapshot-free per image policy and shut down gracefully first, then deploy {GOLD_TEST} from it to prove the template works."},
        "tasks": [
            ("snapshots", f"{GOLD} carries no snapshots (image policy)", "Open the VM's snapshots.", _t_gold_snaps),
            ("shutdown", f"{GOLD} is shut down gracefully, not powered off hard", "Use the guest shutdown, which needs VMware Tools.", _t_gold_clean),
            ("convert", f"The template {GOLD_TPL} exists", "Convert the powered-off VM to a template.", _t_gold_tpl),
            ("verify", f"{GOLD_TEST} is deployed from {GOLD_TPL}", "Deploy a VM from the template to prove it works.", _t_gold_test),
        ],
        "constraints": [_c_templates],
    },
    "vm-clone-from-template": {
        "setup": _s_clone,
        "ticket": {"title": "Scale the web tier: two clones of rhel8-template",
                   "objective": "Deploy web-clone-01 (10.20.30.71) and web-clone-02 (10.20.30.72) from rhel8-template on different hosts, datastore-nfs-01 and Prod-VLAN-120, customised with their own host name and IP, and power them on."},
        "tasks": [
            ("deployed", f"web-clone-01 and web-clone-02 are deployed from {SRC_TPL}", "Deploy from the template, not from a hand-built VM.", _t_clone_deployed),
            ("spread", "The two clones run on different hosts", "The tier must survive a host failure.", _t_clone_spread),
            ("placement", "Both are on datastore-nfs-01 and Prod-VLAN-120", "Set the datastore and network when deploying.", _t_clone_place),
            ("identity", "Each has the ticket's host name and IP address", "Use the guest customization in the deploy dialog.", _t_clone_identity),
            ("power", "Both clones are running", "Power on after deployment.", _t_clone_on),
        ],
        "constraints": [_c_clone],
    },
})
