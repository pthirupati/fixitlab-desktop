"""Action handlers for graded bare-metal labs (state["graded"] is True).

`handle()` is called by `baremetal_engine.apply_action` before the legacy branches. It returns a response dict for an
action it owns, or None to let the legacy handler run (for actions that do not touch the fault model: lock, zone, tags,
DNS, LXD, KVM...). Differences from the legacy handlers, all of which exist to remove one-click shortcuts:

* no default machine id: an action names its machines;
* `maas_commission` does not mark any BMC reachable; the power and PXE paths decide the outcome (`baremetal_physical`);
* `fix_pxe_vlan`, `ipmi_power_on`, `clear_thermal_alert`, `reset_commission` are refused;
* `maas_override_failed_testing` keeps the failed results and records the override.
"""

from __future__ import annotations

from . import baremetal_physical as P

_TRANSIENT = ("Commissioning", "Deploying", "Testing", "Releasing", "Entering rescue mode", "Exiting rescue mode")


def _err(msg: str) -> dict:
    return {"ok": False, "error": msg}


def _ev(state: dict, msg: str, sev: str = "info") -> None:
    from .baremetal_engine import _now_iso
    state.setdefault("events", []).insert(0, {"time": _now_iso(), "message": msg, "severity": sev})


def _mids(payload: dict) -> list[int]:
    if payload.get("machine_ids"):
        return [int(x) for x in payload["machine_ids"]]
    if payload.get("machine_id") is not None:
        return [int(payload["machine_id"])]
    return []


def _target(state: dict, payload: dict):
    mids = _mids(payload)
    if len(mids) != 1:
        return None, _err("Name the machine this applies to")
    m = P.machine(state, mids[0])
    if not m:
        return None, _err(f"Machine {mids[0]} not found")
    return m, None


def _start_phase(state: dict, m: dict, status: str, plan: dict) -> None:
    from . import baremetal_engine as bm
    plan["seq"] = P.next_seq(state)
    m["status"] = status
    m["progress"] = 0
    m["phase_started_at"] = bm._now()
    m["phase_duration"] = plan["duration"]
    m["plan"] = plan


# ── lifecycle ────────────────────────────────────────────────────────────────

def commission(state: dict, payload: dict) -> dict:
    from . import baremetal_engine as bm
    mids = _mids(payload)
    if not mids:
        return _err("Select the machine(s) to commission")
    machines = []
    for mid in mids:
        m = P.machine(state, mid)
        if not m:
            return _err(f"Machine {mid} not found")
        if m["status"] not in ("New", "Ready", "Failed commissioning", "Failed testing", "Failed", "Broken"):
            return _err(f"Machine {mid} is {m['status']}: only New, Ready, Failed or Broken machines can be commissioned "
                        "(release a deployed machine first)")
        if m.get("locked"):
            return _err(f"Machine {mid} is locked")
        machines.append(m)
    for m in machines:
        plan = P.plan_commission(state, m)
        _start_phase(state, m, "Commissioning", plan)
        if plan.get("powered"):
            m["power"] = "on"
        m["pci_devices"], m["commissioning_results"] = [], []
        bm._log(m, "Commissioning started")
        bm._machine_event(m, "Node changed status - Commissioning")
    _ev(state, f"Commissioning started on {', '.join(str(x) for x in mids)}")
    return {"ok": True, "message": "Commissioning started", "machine_ids": mids}


def test(state: dict, payload: dict) -> dict:
    from . import baremetal_engine as bm
    m, err = _target(state, payload)
    if err:
        return err
    if m["status"] not in ("Ready", "Failed testing", "Broken"):
        return _err(f"Machine {m['id']} is {m['status']}: hardware tests run on Ready, Broken or Failed testing machines")
    tests = [t for t in (payload.get("tests") or P.DEFAULT_TESTS) if t in P.TEST_SCRIPTS]
    if not tests:
        return _err("Select at least one test script")
    plan = P.plan_test(m, tests)
    ok, why = P.power_check(state, m)
    reason = ""
    if not ok:
        reason = f"failed to power on the node: {why}"
    else:
        px = P.pxe_check(state, m)
        if not px["ok"]:
            reason = f"the node never network booted ({px['stage']}): {px['reason']}"
    if reason:
        plan = {"kind": "test", "outcome": "fail", "duration": 6, "reason": reason,
                "results": [{"name": tests[0], "status": "failed", "detail": reason}],
                "steps": [(100, f"Hardware testing aborted: {reason}")]}
    m["status_before_test"] = "Ready" if m["status"] == "Failed testing" else m["status"]
    _start_phase(state, m, "Testing", plan)
    m["test_results"] = []
    if not reason:
        m["power"] = "on"
    bm._log(m, "Hardware testing started: " + ", ".join(tests))
    bm._machine_event(m, "Node changed status - Testing")
    _ev(state, f"Testing started on {m['hostname']}")
    return {"ok": True, "message": "Testing started"}


def override_failed_testing(state: dict, payload: dict) -> dict:
    from . import baremetal_engine as bm
    m, err = _target(state, payload)
    if err:
        return err
    if m["status"] != "Failed testing":
        return _err(f"Machine {m['id']} has no failed testing to override (is {m['status']})")
    m["status"] = "Ready"
    m.setdefault("marks", {})["overridden"] = P.next_seq(state)
    bm._log(m, "Failed testing overridden by operator: machine returned to Ready with its failed results kept")
    bm._machine_event(m, "Node changed status - Ready (testing overridden)")
    _ev(state, f"Testing overridden on {m['hostname']}; the failed results are kept", "warning")
    return {"ok": True, "message": "Machine Ready; the failed test results remain on record"}


def deploy(state: dict, payload: dict) -> dict:
    from . import baremetal_engine as bm
    mids = _mids(payload)
    if not mids:
        return _err("Select the machine(s) to deploy")
    name = payload.get("boot_resource") or payload.get("distro_series") or payload.get("os") or ""
    resource = bm._resolve_boot_resource(state, name)
    if name and resource is None:
        return _err(f"Boot resource {name!r} not found: import it under Images first")
    resource = resource or {"name": "ubuntu/jammy", "architecture": "amd64/generic"}
    kernel = payload.get("hwe_kernel") or "ga-22.04"
    if kernel not in ("ga-22.04", "hwe-22.04", "ga-24.04", "hwe-24.04"):
        return _err(f"Unknown kernel {kernel!r}")
    machines = []
    for mid in mids:
        m = P.machine(state, mid)
        if not m:
            return _err(f"Machine {mid} not found")
        if m["status"] not in ("Ready", "Allocated"):
            return _err(f"Machine {mid} must be Ready before deploy (is {m['status']}); New machines are commissioned first")
        if m.get("locked"):
            return _err(f"Machine {mid} is locked")
        if m.get("marks", {}).get("hw_changed"):
            return _err(f"Machine {mid}: hardware changed since it was commissioned; recommission it before deploying")
        machines.append(m)
    os_label = bm._boot_resource_os_label(resource)
    for m in machines:
        plan = P.plan_deploy(state, m, resource, kernel)
        m["owner"] = m.get("owner") or "admin"
        bm._log(m, "Machine allocated")
        bm._machine_event(m, "Node changed status - Allocated")
        _start_phase(state, m, "Deploying", plan)
        m["boot_resource"] = resource.get("name")
        m["pending_os"] = os_label
        m["deploy_source"] = resource.get("source") or ""
        if P.power_check(state, m)[0]:
            m["power"] = "on"
        bm._log(m, f"Deployment started with {resource.get('name')} ({kernel})")
        bm._machine_event(m, "Node changed status - Deploying")
    _ev(state, f"Machine {', '.join(str(x) for x in mids)} deploying {resource.get('name')}")
    return {"ok": True, "message": f"Deploy started ({resource.get('name')}, {kernel})", "machine_ids": mids}


def release(state: dict, payload: dict) -> dict:
    from . import baremetal_engine as bm
    mids = _mids(payload)
    if not mids:
        return _err("Select the machine(s) to release")
    settings = state["maas"].get("settings", {})
    forced = bool(settings.get("enable_disk_erasing_on_release"))
    erase = forced or bool(payload.get("erase") or payload.get("erase_disks"))
    if forced:
        secure, quick = bool(settings.get("disk_erase_with_secure_erase")), bool(settings.get("disk_erase_with_quick_erase"))
    else:
        secure, quick = bool(payload.get("secure_erase")), bool(payload.get("quick_erase"))
    mode = None if not erase else ("secure" if secure else "quick" if quick else "full")
    machines = []
    for mid in mids:
        m = P.machine(state, mid)
        if not m:
            return _err(f"Machine {mid} not found")
        if m["status"] not in ("Deployed", "Allocated", "Failed deployment"):
            return _err(f"Machine {mid} must be Deployed or Allocated to release (is {m['status']})")
        if m.get("locked"):
            return _err(f"Machine {mid} is locked: unlock it before releasing")
        machines.append(m)
    for m in machines:
        _start_phase(state, m, "Releasing", {"kind": "release", "outcome": "ok", "duration": 3, "erase": mode, "reason": "",
                                      "steps": [(50, "Powering down" + (f" and erasing disks ({mode})" if mode else "")),
                                                (100, "Release complete - machine Ready")]})
        bm._log(m, "Releasing machine" + (f" (erase: {mode})" if mode else " (no disk erase)"))
        bm._machine_event(m, "Node changed status - Releasing")
    _ev(state, f"Machine {', '.join(str(x) for x in mids)} releasing")
    return {"ok": True, "message": "Release started" + (f" with {mode} erase" if mode else ""), "machine_ids": mids}


def mark_broken(state: dict, payload: dict) -> dict:
    from . import baremetal_engine as bm
    m, err = _target(state, payload)
    if err:
        return err
    if m["status"] in _TRANSIENT:
        return _err(f"Machine {m['id']} is {m['status']}: abort the operation first")
    marks = m.setdefault("marks", {})
    comment = (payload.get("comment") or payload.get("message") or "").strip()
    m["status_before_broken"] = m["status"]
    m["status"] = "Broken"
    m["owner"] = m.get("owner", "")
    marks["broken"] = P.next_seq(state)
    marks["broken_comment"] = comment
    bm._log(m, f"Marked Broken{(': ' + comment) if comment else ''}")
    bm._machine_event(m, "Node changed status - Broken")
    _ev(state, f"{m['hostname']} marked Broken", "warning")
    return {"ok": True, "message": f"{m['hostname']} marked Broken"}


def mark_fixed(state: dict, payload: dict) -> dict:
    from . import baremetal_engine as bm
    m, err = _target(state, payload)
    if err:
        return err
    if m["status"] != "Broken":
        return _err(f"Machine {m['id']} is not Broken")
    m["status"] = "Ready"
    m.pop("status_before_broken", None)
    m["owner"] = ""
    m.setdefault("marks", {})["fixed"] = P.next_seq(state)
    bm._log(m, "Marked fixed - status Ready (recommission before deploying if hardware changed)")
    bm._machine_event(m, "Node changed status - Ready")
    _ev(state, f"{m['hostname']} marked fixed", "success")
    return {"ok": True, "message": f"{m['hostname']} marked fixed"}


def abort(state: dict, payload: dict) -> dict:
    from . import baremetal_engine as bm
    mids = _mids(payload)
    if not mids:
        return _err("Select the machine(s) whose operation to abort")
    for mid in mids:
        m = P.machine(state, mid)
        if not m:
            return _err(f"Machine {mid} not found")
        cur = m["status"]
        if cur not in ("Commissioning", "Deploying", "Testing", "Releasing"):
            return _err(f"Machine {mid} has no abortable operation (is {cur})")
        m["status"] = {"Commissioning": "Failed commissioning", "Deploying": "Failed deployment"}.get(
            cur, m.pop("status_before_test", None) or "Ready")
        m.pop("plan", None)
        m["phase_started_at"], m["phase_duration"], m["progress"] = None, 0, 0
        bm._log(m, f"Aborted - status {m['status']}")
        bm._machine_event(m, f"Node changed status - {m['status']}")
    _ev(state, "Operation aborted", "warning")
    return {"ok": True, "message": "Operation aborted", "machine_ids": mids}


def power(state: dict, payload: dict) -> dict:
    mids = _mids(payload)
    if not mids:
        return _err("Select the machine(s) to power")
    for mid in mids:
        m = P.machine(state, mid)
        if not m:
            return _err(f"Machine {mid} not found")
        target = (payload.get("power") or ("off" if m.get("power") == "on" else "on")).lower()
        ok, why = P.power_check(state, m)
        if not ok:
            return _err(f"Failed to power {target} {m['hostname']}: {why}")
        m["power"] = "on" if target == "on" else "off"
    return {"ok": True, "message": f"Power updated for {len(mids)} machine(s)", "machine_ids": mids}


def ipmi_power(state: dict, payload: dict) -> dict:
    m, err = _target(state, payload)
    if err:
        return err
    verb = (payload.get("verb") or payload.get("power") or "status").lower()
    if verb == "status":
        return {"ok": True, "message": f"Chassis Power is {m.get('power', 'off')}", "power": m.get("power", "off")}
    bmc = m["bmc"]
    if bmc.get("net") != "up" or not bmc.get("lan_enabled", True):
        return _err(f"IPMI to {m['hostname']} failed: BMC unreachable over the management network")
    m["power"] = "on" if verb in ("on", "cycle") else "off"
    return {"ok": True, "message": f"Chassis Power {verb}", "power": m["power"]}


# ── power control and BMC ────────────────────────────────────────────────────

def set_power_params(state: dict, payload: dict) -> dict:
    m, err = _target(state, payload)
    if err:
        return err
    if m["status"] in _TRANSIENT:
        return _err(f"Machine {m['id']} is {m['status']}: wait for it to finish or abort it first")
    ptype = (payload.get("power_type") or "").lower()
    if ptype not in P.POWER_TYPES:
        return _err(f"Power type must be one of {', '.join(P.POWER_TYPES)}")
    pp = m["power_params"]
    pp["power_type"] = ptype
    for key in ("power_address", "power_user", "power_driver", "privilege_level"):
        if payload.get(key) is not None and str(payload[key]).strip() != "":
            pp[key] = str(payload[key]).strip()
    if payload.get("power_pass"):
        pp["power_pass"] = str(payload["power_pass"])
    if ptype == "manual":
        pp["power_address"] = pp.get("power_address", "")
    m["power_check"] = None
    P.sync_views(m)
    from . import baremetal_engine as bm
    bm._log(m, f"Power configuration saved: type {ptype}")
    return {"ok": True, "message": f"Power configuration saved for {m['hostname']}"}


def check_power(state: dict, payload: dict) -> dict:
    m, err = _target(state, payload)
    if err:
        return err
    ok, why = P.power_check(state, m)
    m["power_check"] = {"ok": ok, "message": why, "seq": P.next_seq(state)}
    m.setdefault("marks", {})["power_checked"] = m["power_check"]["seq"]
    return {"ok": True, "message": ("Power OK: " if ok else "Power check failed: ") + why, "power_ok": ok}


def run_ipmitool(state: dict, payload: dict) -> dict:
    m, err = _target(state, payload)
    if err:
        return err
    code, out = P.ipmitool(state, m, str(payload.get("command") or ""))
    return {"ok": True, "exit": code, "output": out, "message": "ipmitool finished"}


def console(state: dict, payload: dict) -> dict:
    m, err = _target(state, payload)
    if err:
        return err
    if m["bmc"].get("net") != "up":
        return {"ok": True, "console": ["Serial-over-LAN unavailable: BMC unreachable"]}
    if m.get("power") != "on" and m["status"] not in ("Commissioning", "Deploying", "Testing"):
        return {"ok": True, "console": ["(machine is powered off)"]}
    return {"ok": True, "console": P.boot_console(state, m)}


def work_order(state: dict, payload: dict) -> dict:
    from . import baremetal_engine as bm
    m, err = _target(state, payload)
    if err:
        return err
    if m["status"] != "Broken" or m.get("power") != "off":
        return _err("DC-Ops only works on a machine that is marked Broken and powered off; "
                    "mark it Broken (with a comment naming the fault) and power it off first")
    if m.get("locked"):
        return _err("The machine is locked")
    kind, comp = payload.get("kind") or "", (payload.get("component") or "").strip()
    hw = m["hw"]
    if kind == "replace_dimm":
        d = next((x for x in hw["dimms"] if x["slot"].lower() == comp.lower().replace("dimm_", "")), None)
        if not d:
            return _err(f"No DIMM slot {comp!r} (slots: {', '.join(x['slot'] for x in hw['dimms'])})")
        d["status"] = "ok"
        what = f"DIMM_{d['slot']}"
    elif kind == "replace_disk":
        d = next((x for x in hw["disks"] if x["name"] == comp), None)
        if not d:
            return _err(f"No disk {comp!r}")
        d.update(smart="PASSED", wiped=None)
        what = comp
    elif kind == "replace_fan":
        f = next((x for x in hw["fans"] if x["id"].lower() == comp.lower().replace(" ", "")), None)
        if not f:
            return _err(f"No fan {comp!r} (fans: {', '.join(x['id'] for x in hw['fans'])})")
        f.update(status="ok", rpm=9100)
        what = f["id"]
    elif kind == "clear_airflow":
        hw["airflow_blocked"] = False
        what = "airflow obstruction"
    elif kind == "reseat_gpu":
        if not hw.get("gpu"):
            return _err(f"{m['hostname']} has no GPUs")
        slot = comp.upper().replace(" ", "")
        if slot not in P.GPU_SLOTS:
            return _err(f"No GPU slot {comp!r} (slots: {', '.join(P.GPU_SLOTS)})")
        hw["gpu_missing"] = [g for g in hw.get("gpu_missing", []) if g != slot]
        what = slot
    elif kind == "restore_bmc_link":
        m["bmc"]["net"] = "up"
        what = "BMC management cable"
    else:
        return _err("Work order type must be replace_dimm, replace_disk, replace_fan, reseat_gpu, clear_airflow or restore_bmc_link")
    seq = P.next_seq(state)
    hw["replaced"].append(what)
    m["work_orders"].append({"id": f"WO-{seq}", "kind": kind, "component": what, "note": payload.get("note", ""),
                             "status": "completed"})
    marks = m.setdefault("marks", {})
    marks["repaired"] = seq
    marks["hw_changed"] = True
    P.sync_views(m)
    bm._log(m, f"DC-Ops work order WO-{seq} completed: {kind} {what}")
    _ev(state, f"DC-Ops completed WO-{seq} on {m['hostname']}: {kind} {what}", "success")
    return {"ok": True, "message": f"Work order WO-{seq} completed: {kind.replace('_', ' ')} {what}"}


# ── network plane ────────────────────────────────────────────────────────────

def vlan_configure(state: dict, payload: dict) -> dict:
    v = P.vlan(state, payload.get("vlan", ""))
    if not v:
        return _err(f"VLAN {payload.get('vlan')!r} not found")
    sn = P.subnet_for_vlan(state, v["name"])
    if payload.get("relay_vlan") is not None and "dhcp_on" not in payload:
        target = (payload.get("relay_vlan") or "").strip()
        if not target:
            v["relay_vlan"] = None
            return {"ok": True, "message": f"DHCP relay removed from {v['name']}"}
        if v.get("dhcp_on"):
            return _err(f"VLAN {v['name']} serves DHCP itself: turn DHCP off before relaying it elsewhere")
        t = P.vlan(state, target)
        if not t or t is v:
            return _err(f"Relay target {target!r} is not another VLAN")
        if not t.get("dhcp_on"):
            return _err(f"Relay target {target} does not serve DHCP")
        v["relay_vlan"] = target
        return {"ok": True, "message": f"VLAN {v['name']} now relays DHCP to {target}"}
    on = payload.get("dhcp_on")
    if on is None:
        return _err("Say whether DHCP should be on or off")
    if on:
        rack = P.controller(state, payload.get("primary_rack") or v.get("primary_rack") or "rack-1")
        if not rack or rack.get("type") != "rack":
            return _err("Pick a rack controller to serve DHCP")
        if v["name"] not in (rack.get("vlans") or []):
            return _err(f"{rack['name']} has no interface on VLAN {v['name']}: a rack can only serve DHCP on VLANs it is "
                        "connected to; relay this VLAN to one that has a rack instead")
        if not sn or not any(r.get("type") == "dynamic" for r in sn.get("ranges", [])):
            return _err(f"Cannot enable DHCP on {v['name']}: no subnet on this VLAN has a dynamic range")
        v.update(dhcp_on=True, primary_rack=rack["name"], relay_vlan=None)
        _ev(state, f"DHCP enabled on VLAN {v['name']} via {rack['name']}", "success")
        return {"ok": True, "message": f"DHCP enabled on VLAN {v['name']}"}
    v.update(dhcp_on=False, primary_rack=None)
    _ev(state, f"DHCP disabled on VLAN {v['name']}", "warning")
    return {"ok": True, "message": f"DHCP disabled on VLAN {v['name']}"}


def subnet_range(state: dict, payload: dict) -> dict:
    sn = next((s for s in state["maas"]["subnets"] if s["cidr"] == payload.get("cidr")), None)
    if not sn:
        return _err("Subnet not found")
    import ipaddress
    op = payload.get("op") or "add"
    if op == "remove":
        before = len(sn["ranges"])
        sn["ranges"] = [r for r in sn["ranges"] if r["start"] != payload.get("start")]
        return {"ok": before != len(sn["ranges"]), "message": "Range removed"} if before != len(sn["ranges"]) else _err("Range not found")
    try:
        a, b = ipaddress.ip_address(payload.get("start", "")), ipaddress.ip_address(payload.get("end", ""))
        net = ipaddress.ip_network(sn["cidr"])
    except ValueError:
        return _err("Start and end must be valid IP addresses")
    if a not in net or b not in net or int(b) < int(a):
        return _err(f"The range must be an ascending pair of addresses inside {sn['cidr']}")
    gw = ipaddress.ip_address(sn["gateway"]) if sn.get("gateway") else None
    if gw is not None and int(a) <= int(gw) <= int(b):
        return _err(f"The range includes the gateway {sn['gateway']}")
    for r in sn["ranges"]:
        if int(a) <= int(ipaddress.ip_address(r["end"])) and int(b) >= int(ipaddress.ip_address(r["start"])):
            return _err("The range overlaps an existing range")
    sn["ranges"].append({"type": "dynamic", "start": str(a), "end": str(b)})
    return {"ok": True, "message": f"Dynamic range {a} - {b} added to {sn['cidr']}"}


def _editable(m: dict) -> str:
    if m["status"] in ("Deployed", "Deploying", "Commissioning", "Testing", "Releasing", "Rescue mode"):
        return f"{m['hostname']} is {m['status']}: release it first, network and storage can only change on a machine that is not in use"
    return ""


def iface_edit(state: dict, payload: dict) -> dict:
    m, err = _target(state, payload)
    if err:
        return err
    if bad := _editable(m):
        return _err(bad)
    ok, why = P.iface_edit(state, m, payload)
    return {"ok": ok, "message": why} if ok else _err(why)


def bond_create(state: dict, payload: dict) -> dict:
    m, err = _target(state, payload)
    if err:
        return err
    if bad := _editable(m):
        return _err(bad)
    ok, why = P.bond_create(m, payload)
    return {"ok": ok, "message": why} if ok else _err(why)


def vlan_iface_add(state: dict, payload: dict) -> dict:
    m, err = _target(state, payload)
    if err:
        return err
    if bad := _editable(m):
        return _err(bad)
    ok, why = P.vlan_iface_add(state, m, payload)
    return {"ok": ok, "message": why} if ok else _err(why)


def storage_op(state: dict, payload: dict) -> dict:
    m, err = _target(state, payload)
    if err:
        return err
    if bad := _editable(m):
        return _err(bad)
    if m["status"] == "New":
        return _err("Commission the machine first: MAAS has no disk inventory for it yet")
    ok, why = P.storage_op(m, payload.get("op", ""), payload)
    return {"ok": ok, "message": why} if ok else _err(why)


def apply_layout(state: dict, payload: dict) -> dict:
    m, err = _target(state, payload)
    if err:
        return err
    if bad := _editable(m):
        return _err(bad)
    if m["status"] == "New":
        return _err("Commission the machine first: MAAS has no disk inventory for it yet")
    ok, why = P.apply_layout(m, payload.get("layout") or payload.get("storage_layout") or "flat")
    return {"ok": ok, "message": why, "storage_layout": m["storage_cfg"]["layout"]} if ok else _err(why)


def probe(state: dict, payload: dict) -> dict:
    m, err = _target(state, payload)
    if err:
        return err
    kind = payload.get("kind") or "ping"
    dep = m.get("deployed") or {}
    if m["status"] != "Deployed" or not dep:
        return {"ok": True, "reachable": False, "output": f"{kind}: {m['hostname']} is not deployed"}
    ip = payload.get("ip") or ""
    net = dep.get("net") or []
    row = next((n for n in net if n["ip"] == ip), None) if ip else (net[0] if net else None)
    if row is None and not net:
        # no static interface: reachable on its provisioning address
        ok, ip = True, m.get("ip") or ""
        out = f"{kind} {ip}: reply from {ip} (provisioning network)"
    elif row is None:
        ok, out = False, f"{kind} {ip}: no such address on {m['hostname']}"
    else:
        ok = row["reachable"]
        ip = row["ip"]
        out = (f"{kind} {ip}: reply from {ip}: time=0.4 ms" if ok else f"{kind} {ip}: Destination Host Unreachable ({row['reason']})")
    seq = P.next_seq(state)
    m.setdefault("probes", []).append({"ip": ip, "kind": kind, "reachable": ok, "seq": seq})
    m["marks"]["probed"] = seq
    return {"ok": True, "reachable": ok, "output": out}


def refuse(msg: str):
    return lambda state, payload: _err(msg)


HANDLERS = {
    "maas_commission": commission, "maas_test": test, "maas_override_failed_testing": override_failed_testing,
    "maas_deploy": deploy, "maas_release": release, "maas_mark_broken": mark_broken, "maas_mark_fixed": mark_fixed,
    "maas_abort": abort, "maas_power": power, "ipmi_power": ipmi_power,
    "bm_set_power_params": set_power_params, "bm_check_power": check_power, "bm_ipmitool": run_ipmitool,
    "bm_console": console, "bm_work_order": work_order, "bm_vlan_configure": vlan_configure,
    "bm_subnet_range": subnet_range, "bm_iface_edit": iface_edit, "maas_create_bond": bond_create,
    "bm_vlan_iface_add": vlan_iface_add, "bm_storage_op": storage_op, "maas_apply_storage_layout": apply_layout,
    "bm_probe": probe,
    "maas_dhcp_toggle": refuse("DHCP is configured per VLAN: open Subnets and configure DHCP on the VLAN the machines boot from."),
    "maas_enlist": refuse("The machines in this lab are already enlisted; work with the ones listed under Machines."),
    "maas_add_machine": refuse("The machines in this lab are already enlisted; work with the ones listed under Machines."),
}
for _name, _msg in P.GRADED_SHORTCUTS.items():
    HANDLERS[_name] = refuse(_msg)


def handle(state: dict, action: str, payload: dict) -> dict | None:
    fn = HANDLERS.get(action)
    return fn(state, payload) if fn else None
