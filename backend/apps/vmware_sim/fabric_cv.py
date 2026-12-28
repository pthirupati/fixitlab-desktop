"""Commvault ⇄ VMware linkage: the CommCell protects the VMs that live in the lab's VMware session.

One lab session owns a CommCell state and a VMware state. This module keeps a *derived* view of the
VMware inventory inside the CommCell state (`vmware_vms`, `vmware_datastores`, VMware-sourced clients)
and lets the two sides act on each other for real:

- a VM backup is refused or fails for reasons that live in the VMware state (the VM is gone, its datastore is
  inaccessible or has no headroom for the snapshot delta, it carries a stale snapshot chain);
- a completed backup records the VM's hardware at backup time, so a deleted VM can be restored;
- a VM restore creates (or overwrites) a real VM in the VMware session, on a datastore chosen in the wizard.

Nothing here reads a marker file: every fact is read from the other session at the time it is asked.

Modelled simplifications (also in each lab's `limitations`; not compared with a real CommCell or vCenter):
- a VSA backup needs free datastore space of HEADROOM_PCT of capacity for the snapshot delta, and tolerates at
  most SNAPSHOT_LIMIT pre-existing snapshots; the real thresholds depend on change rate, VMware version and
  Commvault service pack.
- restored guests carry no file content; only the VM definition (CPU, memory, disk, network, guest OS) is restored.
- outside the cv-vmware-* labs only powered-on VMs are discovered as clients (existing lab behaviour); inside them
  the VSA discovers every VM, as the real Virtual Server Agent does.
"""

from __future__ import annotations

PREFIX = "cv-vmware-"
VSA_GROUP = "VMware-Prod"
HEADROOM_PCT = 5
SNAPSHOT_LIMIT = 2


def linked(slug: str | None) -> bool:
    return (slug or "").lower().startswith(PREFIX)


def _vmw():
    from . import engine as vmw
    return vmw


def _client_name(vm: dict) -> str:
    return vm.get("hostname") or vm.get("name") or vm.get("id")


def _ds(vstate: dict, ds_id: str | None) -> dict:
    return next((d for d in vstate.get("datastores", []) if d.get("id") == ds_id), {})


def _vm_by_name(vstate: dict, name: str) -> dict | None:
    return next((v for v in vstate.get("vms", []) if v.get("name") == name), None)


def headroom_gb(ds: dict) -> float:
    return float(ds.get("capacity_gb") or 0) * HEADROOM_PCT / 100.0


def blocker(state: dict, client: dict) -> str:
    """Why a VM-level backup cannot run right now ('' = nothing blocks it); reads the derived VMware view."""
    if client.get("source") != "VMware":
        return ""
    view = next((v for v in state.get("vmware_vms", []) if v["client"] == client.get("name")), None)
    if view is None or not view["present"]:
        return f"VM {client.get('name')} no longer exists in vCenter inventory — there is nothing to back up"
    if not view["datastore_ok"]:
        return f"Cannot read the disks of {view['name']}: datastore {view['datastore']} is not accessible to the VSA proxy"
    if state.get("vsa"):
        if client.get("name") not in state["vsa"].get("content", []):
            return (f"{view['name']} is not in the content of any VSA subclient — add it to the "
                    f"{VSA_GROUP} VM group first")
        if view["datastore_free_gb"] < view["datastore_headroom_gb"]:
            return (f"Datastore {view['datastore']} has {view['datastore_free_gb']:.0f} GB free, below the "
                    f"{view['datastore_headroom_gb']:.0f} GB the snapshot delta needs ({HEADROOM_PCT}% of capacity)")
        if view["snapshots"] > SNAPSHOT_LIMIT:
            return (f"{view['name']} already has {view['snapshots']} snapshots — the VSA will not stack another "
                    f"on a chain deeper than {SNAPSHOT_LIMIT}; delete or consolidate them first")
    return ""


def vm_spec(vstate: dict, client_name: str) -> dict | None:
    vm = next((v for v in vstate.get("vms", []) if _client_name(v) == client_name), None)
    if not vm:
        return None
    ds = _ds(vstate, vm.get("datastore_id"))
    return {
        "vm_id": vm["id"], "name": vm["name"], "hostname": vm.get("hostname"), "host_id": vm.get("host_id"),
        "datastore_id": vm.get("datastore_id"), "datastore": ds.get("name"), "network_id": vm.get("network_id"),
        "cpu": vm.get("cpu"), "memory_mb": vm.get("memory_mb"), "disk_gb": vm.get("disk_gb"),
        "guest_os": vm.get("guest_os"), "guest_os_version": vm.get("guest_os_version"), "ip": vm.get("ip"),
        "annotation": vm.get("annotation") or "",
    }


# ── discovery / derived view ────────────────────────────────────────────────

def _entry(session_id: str, slug: str):
    vmw = _vmw()
    if linked(slug):
        return vmw._ensure_session(str(session_id), slug)
    return vmw._load_session(str(session_id))


def sync(state: dict, session_id: str, slug: str = "") -> bool:
    """Refresh the VMware-derived view inside the CommCell state. Returns True when `state` changed."""
    import json
    before = json.dumps({k: state.get(k) for k in ("clients", "vmware_vms", "vmware_datastores", "vsa")}, sort_keys=True, default=str)
    try:
        ventry = _entry(session_id, slug)
    except Exception:
        return False
    if not ventry or not ventry.get("state"):
        return False
    vstate = ventry["state"]
    is_lab = linked(slug)
    if is_lab:
        _setup_once(state, session_id, slug, ventry)
        vstate = ventry["state"]
    clients = state.setdefault("clients", [])
    by_name = {c.get("name"): c for c in clients}
    views, seen = [], set()
    for vm in vstate.get("vms", []):
        name = _client_name(vm)
        if not name:
            continue
        if not is_lab and vm.get("power") != "poweredOn" and name not in by_name:
            continue
        ds = _ds(vstate, vm.get("datastore_id"))
        c = by_name.get(name)
        if c is None:
            c = {"id": f"vmware-{vm['id']}", "name": name, "status": "online", "backup_health": "unprotected",
                 "source": "VMware"}
            if vm.get("power") == "poweredOn":
                c["backup_health"] = "protected"
            clients.append(c)
            by_name[name] = c
        if c.get("source") == "VMware":
            c.update(os=vm.get("guest_os_version") or vm.get("guest_os") or "Linux", ip=vm.get("ip") or "",
                     vm_id=vm["id"], vm_present=True)
        seen.add(name)
        views.append({
            "client": name, "name": vm["name"], "vm_id": vm["id"], "power": vm.get("power"),
            "datastore": ds.get("name"), "datastore_ok": ds.get("accessible", True) is not False,
            "datastore_free_gb": float(ds.get("free_gb") or 0), "datastore_headroom_gb": headroom_gb(ds),
            "snapshots": len(vm.get("snapshots") or []), "disk_gb": vm.get("disk_gb"),
            "present": True, "restored_by": vm.get("restored_by"),
            "in_vsa_group": name in (state.get("vsa") or {}).get("content", []),
        })
    for c in clients:
        if c.get("source") == "VMware" and c.get("name") not in seen:
            c["vm_present"] = False
            spec = next((p.get("vm_spec") for p in state.get("recovery_points", [])
                         if p.get("client") == c["name"] and p.get("vm_spec")), None) or {}
            views.append({"client": c["name"], "name": spec.get("name") or c["name"], "vm_id": c.get("vm_id"), "power": None,
                          "datastore": None, "datastore_ok": False, "datastore_free_gb": 0.0,
                          "datastore_headroom_gb": 0.0, "snapshots": 0, "disk_gb": None, "present": False,
                          "restored_by": None, "in_vsa_group": c.get("name") in (state.get("vsa") or {}).get("content", [])})
    state["vmware_vms"] = views
    for view in views:  # blocker() reads the view just stored above
        c = by_name.get(view["client"]) or {}
        view["protection"] = c.get("backup_health", "unprotected")
        view["blocker"] = blocker(state, c) if c else ""
    state["vmware_datastores"] = [
        {"id": d["id"], "name": d["name"], "capacity_gb": d.get("capacity_gb"), "free_gb": d.get("free_gb"),
         "accessible": d.get("accessible", True) is not False}
        for d in vstate.get("datastores", [])]
    return json.dumps({k: state.get(k) for k in ("clients", "vmware_vms", "vmware_datastores", "vsa")}, sort_keys=True, default=str) != before


# ── per-lab VMware-side setup (runs once per session) ───────────────────────

def _setup_once(state: dict, session_id: str, slug: str, ventry: dict) -> None:
    vsa = state.setdefault("vsa", {"content": [], "group": VSA_GROUP})
    if vsa.get("setup_done"):
        return
    vsa["setup_done"] = True
    from .commvault_vmware_labs import setup_lab
    setup_lab(slug, state, str(session_id))
    # setup drives the real VMware actions, which persist their own writes; reload so we don't clobber them.
    ventry.clear()
    ventry.update(_vmw()._load_session(str(session_id)) or {})


# ── actions ─────────────────────────────────────────────────────────────────

def _err(msg: str) -> dict:
    return {"ok": False, "error": msg}


def add_vm_to_group(state: dict, payload: dict) -> dict:
    vsa = state.get("vsa")
    if vsa is None:
        return _err("This CommCell has no VSA VM group to edit")
    name = payload.get("client") or payload.get("vm") or ""
    c = next((x for x in state.get("clients", []) if x.get("name") == name and x.get("source") == "VMware"), None)
    if not c:
        return _err(f"'{name}' is not a VMware VM known to this CommCell")
    if name in vsa["content"]:
        return _err(f"{name} is already in the {VSA_GROUP} VM group")
    vsa["content"].append(name)
    return {"ok": True, "message": f"{name} added to the {VSA_GROUP} VM group"}


def restore_vm(state: dict, session_id: str, payload: dict, make_job) -> dict:
    """Validate a full-VM restore and queue its job; the VM itself is created when the job completes."""
    from . import commvault_engine as eng
    client = payload.get("client") or ""
    point, err = eng._select_recovery_point(state, client, point_id=payload.get("recovery_point") or "",
                                            copy_name=payload.get("copy") or "primary")
    if not point:
        return _err(err)
    spec = point.get("vm_spec")
    if not spec:
        return _err(f"Recovery point {point['id']} is not a VM-level backup — it carries no VM definition to restore")
    ventry = _vmw()._load_session(str(session_id))
    if not ventry:
        return _err("The VMware side of this lab is not available yet — open the VMware console once")
    plan, err = _restore_plan(ventry["state"], spec, payload)
    if err:
        return _err(err)
    job = make_job(point, plan)
    job["vm_restore"] = plan
    return {"ok": True, "message": f"VM restore of {spec['name']} started from {point['id']}",
            "job_id": job["id"], "recovery_point": point["id"]}


def _restore_plan(vstate: dict, spec: dict, payload: dict) -> tuple[dict, str]:
    name = (payload.get("name") or spec["name"]).strip()
    overwrite = bool(payload.get("overwrite"))
    ds = next((d for d in vstate.get("datastores", [])
               if d.get("id") == (payload.get("datastore_id") or spec["datastore_id"])), None)
    if not ds:
        return {}, "Target datastore not found"
    existing = _vm_by_name(vstate, name)
    if existing and not overwrite:
        return {}, f"A VM named '{name}' already exists — choose a new name or restore with overwrite"
    if existing and existing.get("power") == "poweredOn":
        return {}, f"{name} is powered on — power it off before overwriting it"
    if not existing and overwrite:
        return {}, f"Nothing to overwrite: no VM named '{name}' exists"
    err = _datastore_fit(vstate, ds, spec["disk_gb"], existing)
    return ({"name": name, "datastore_id": ds["id"], "datastore": ds["name"], "overwrite": overwrite}, err)


def _datastore_fit(vstate: dict, ds: dict, disk_gb: int, existing: dict | None) -> str:
    if ds.get("accessible", True) is False:
        return f"Datastore {ds['name']} is not accessible — pick another datastore or fix it in vCenter"
    if ds.get("read_only"):
        return f"Datastore {ds['name']} is read-only — the restore cannot write the VM there"
    reclaim = float(existing.get("disk_gb") or 0) if existing and existing.get("datastore_id") == ds["id"] else 0.0
    free = float(ds.get("free_gb") or 0) + reclaim
    if free < float(disk_gb):
        return (f"Datastore {ds['name']} has {free:.0f} GB free but the VM needs {disk_gb} GB — "
                "pick a datastore with room or add capacity in vCenter")
    return ""


def complete_vm_restore(state: dict, job: dict) -> None:
    """The restore job finished moving data: create the VM in VMware, re-checking what may have changed."""
    from . import commvault_engine as eng
    sid = state.get("session_id") or ""
    point = next((p for p in state.get("recovery_points", []) if p.get("id") == job.get("recovery_point")), None)
    spec = (point or {}).get("vm_spec")
    plan = job["vm_restore"]

    def fail(msg: str) -> None:
        job["status"], job["finish_status"] = "failed", "failed"
        job["verified"], job["verify_message"], job["fail_reason"] = False, msg, msg
        eng._event(state, f"Restore job {job['id']} failed: {msg}", "error")

    if not spec:
        return fail("Recovery point no longer available at restore time")
    vmw = _vmw()
    ventry = vmw._load_session(str(sid))
    if not ventry:
        return fail("The VMware session is gone")
    vstate = ventry["state"]
    existing = _vm_by_name(vstate, plan["name"])
    ds = _ds(vstate, plan["datastore_id"])
    err = _datastore_fit(vstate, ds, spec["disk_gb"], existing) if ds else "Target datastore no longer exists"
    if err:
        return fail(err)
    if existing and not plan["overwrite"]:
        return fail(f"A VM named '{plan['name']}' appeared in the meantime")
    if existing:
        if existing.get("power") == "poweredOn":
            return fail(f"{plan['name']} was powered on before the restore could overwrite it")
        res = vmw.apply_action(str(sid), "delete_vm", {"vm_id": existing["id"]})
        if not res.get("ok"):
            return fail(res.get("error") or "Could not remove the VM being overwritten")
    host = next((h for h in vstate.get("hosts", []) if h.get("id") == spec.get("host_id")
                 and h.get("status") == "connected"), None) or next(
        (h for h in vstate.get("hosts", []) if h.get("status") == "connected"), None)
    res = vmw.apply_action(str(sid), "create_vm", {
        "name": plan["name"], "host_id": (host or {}).get("id"), "datastore_id": plan["datastore_id"],
        "network_id": spec.get("network_id"), "guest_os": spec.get("guest_os"), "cpu": spec.get("cpu"),
        "memory_mb": spec.get("memory_mb"), "disk_gb": spec.get("disk_gb"), "annotation": spec.get("annotation")})
    if not res.get("ok"):
        return fail(res.get("error") or "VMware refused to create the VM")
    ventry = vmw._load_session(str(sid))
    vm = next((v for v in ventry["state"]["vms"] if v["id"] == res["vm_id"]), None)
    if vm is not None:
        vm.update(ip=spec.get("ip") or vm.get("ip"), guest_os_version=spec.get("guest_os_version") or vm.get("guest_os_version"),
                  hostname=(spec.get("hostname") if plan["name"] == spec["name"] else f"{plan['name']}.fixitlab.local")
                  or vm.get("hostname"),
                  restored_by={"job": job["id"], "point": point["id"], "datastore": plan["datastore"]})
        vmw._save_session(str(sid), ventry)
    job["verified"] = True
    job["verify_message"] = (f"VM {plan['name']} created in vCenter on {plan['datastore']} "
                             f"({spec['disk_gb']} GB) from {point['id']}")
    job["vm_created"] = res["vm_id"]
    eng._event(state, f"Restore job {job['id']} completed: {job['verify_message']}", "success")
