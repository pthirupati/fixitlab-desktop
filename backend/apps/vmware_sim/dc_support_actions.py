"""Engine actions for the Dell-style field-support workflow. Hooked in at the top of `datacenter_engine.apply_action`.

New actions (all `support_*`): open_case, attach_diagnostics, dispatch_part, receive_part, prechecks, replace_part,
postchecks, clear_sel, close_case, run_epsa, update_firmware, crash_cart, bmc_probe, bmc_reset, cmdb_audit, cmdb_sync.

In a support-graded session (`state["support_graded"]`) the engine's one-click shortcuts are refused or replaced:
`replace_*`, `replace_dimm_slot`, service-mode `hotswap_psu`, `update_firmware`, `bmc_flash_target`, `bios_flash`,
`open_vendor_ticket`/`resolve_vendor_ticket` are refused; `bmc_run_diagnostics` and `bmc_update_network` run through the
computed model below.

SIMULATED workflow shape, not Dell's process or data (see dc_support_model).
"""

from __future__ import annotations

from . import dc_support_model as m

CASE_STATES = ["open", "diagnostics_attached", "part_dispatched", "part_received", "prechecks_done",
               "part_replaced", "postchecks_passed", "closed"]

# symptom -> (ePSA suites that cover it, part kinds the case may dispatch)
SYMPTOMS = {
    "psu_failure": ({"Power", "Quick", "Burn-In"}, {"psu"}),
    "memory_ecc": ({"Memory", "Quick", "Burn-In"}, {"dimm"}),
    "drive_failure": ({"Storage", "Quick", "Burn-In"}, {"disk"}),
    "fan_failure": ({"Thermal", "Quick", "Burn-In"}, {"fan"}),
    "nic_failure": ({"Network", "PCIe", "Quick", "Burn-In"}, {"nic"}),
}

SHORTCUTS_REFUSED = {
    "replace_nic", "replace_disk", "replace_motherboard", "replace_cpu", "replace_gpu", "replace_power", "replace_psu",
    "replace_fan", "replace_dimm", "replace_pcie", "replace_raid", "replace_hba", "replace_dimm_slot", "part_remove", "part_fit",
    "update_firmware", "bmc_flash_target", "bios_flash", "open_vendor_ticket", "resolve_vendor_ticket",
}
SHORTCUT_MESSAGE = ("This lab follows the support workflow: open a case, attach diagnostics, get the part dispatched, "
                    "receive it and replace it under that case (support_* actions). One-click replace, flash and "
                    "vendor-ticket shortcuts are disabled here.")

def _refuse(state: dict, error: str, **extra) -> dict:
    sup = m.state_support(state)
    sup["refusals"].insert(0, {"seq": sup["seq"], "error": error})
    del sup["refusals"][40:]
    return {"ok": False, "error": error, **extra}


def _case(state: dict, case_id: str) -> dict | None:
    return next((c for c in m.state_support(state)["cases"] if c["id"] == case_id), None)


def case_at_least(case: dict, status: str) -> bool:
    return CASE_STATES.index(case["status"]) >= CASE_STATES.index(status)


def _sel(srv: dict, severity: str, message: str) -> None:
    from . import datacenter_engine as eng
    srv.setdefault("bmc", {}).setdefault("sel", []).insert(0, {"time": eng._now_iso(), "severity": severity, "message": message})


# ── entry point ─────────────────────────────────────────────────────────────

def intercept(session_id: str, entry: dict, action: str, payload: dict) -> dict | None:
    """Handle an action, or return None to let the engine's own handler run."""
    state = entry["state"]
    graded = bool(state.get("support_graded"))
    is_support = action.startswith("support_")
    if not is_support:
        if not graded:
            return None
        if action in SHORTCUTS_REFUSED:
            return _refuse(state, SHORTCUT_MESSAGE)
        if action == "service_mode_action" and payload.get("op") == "hotswap_psu":
            return _refuse(state, SHORTCUT_MESSAGE)
        if action == "bmc_run_diagnostics":
            action = "support_run_epsa"
        elif action == "bmc_update_network":
            action = "support_idrac_settings"
        else:
            return None
    from . import datacenter_engine as eng
    handler = _HANDLERS.get(action)
    if handler is None:
        return {"ok": False, "error": f"Unknown support action: {action}"}
    m.state_support(state)
    result = handler(state, payload)
    eng._save(session_id, entry)  # refusals are saved too: they are recorded in state as evidence
    if result.pop("_asset", None):
        eng._sync_identity(session_id, state)
    return result


def _server(state: dict, payload: dict, key: str = "asset_id") -> dict | None:
    from . import datacenter_engine as eng
    asset = payload.get(key) or state.get("selected_asset") or ""
    return eng._find_server(state, asset)


def _event(state: dict, message: str, severity: str = "info") -> None:
    from . import datacenter_engine as eng
    eng._event(state, message, severity)


# ── diagnostics ─────────────────────────────────────────────────────────────

def _run_epsa(state: dict, p: dict) -> dict:
    srv = _server(state, p)
    if not srv:
        return _refuse(state, f"Asset {p.get('asset_id')} not found")
    suite = p.get("suite") or "Quick"
    if suite not in m.SUITE_KINDS:
        return _refuse(state, f"Unknown diagnostics suite {suite}: choose one of {', '.join(m.SUITE_KINDS)}")
    if srv.get("power_state") != "on":
        return _refuse(state, f"{srv.get('hostname')} is powered off: the diagnostics boot the host into the pre-boot test environment, power it on first")
    m.sync_components(srv)
    report = m.run_epsa(state, srv, suite)
    bmc = srv.setdefault("bmc", {})
    diag = bmc.setdefault("diagnostics", {})
    from . import datacenter_engine as eng
    diag.update(last_run=eng._now_iso(), result=report["result"], suite=suite, report_id=report["id"])
    _sel(srv, "warning" if report["result"] != "PASS" else "info", f"ePSA {suite} {report['id']}: {report['result']}")
    _event(state, f"ePSA {suite} on {srv['id']} = {report['result']} ({len(report['findings'])} finding(s))")
    return {"ok": True, "message": f"{suite} diagnostics {report['result']}", "report": report, "bmc": bmc, "_asset": srv["id"]}


# ── support case lifecycle ──────────────────────────────────────────────────

def _open_case(state: dict, p: dict) -> dict:
    srv = _server(state, p)
    tag = str(p.get("service_tag") or "").strip().upper()
    if not tag:
        return _refuse(state, "A support case needs the chassis service tag")
    if srv is None:
        srv = next((s for s in state.get("servers") or [] if str(s.get("service_tag") or "").upper() == tag), None)
    if srv is None:
        return _refuse(state, f"No asset with service tag {tag} is under this contract")
    if str(srv.get("service_tag") or "").upper() != tag:
        return _refuse(state, f"Service tag {tag} does not belong to {srv.get('hostname')} (its chassis tag is on the pull-out label): check the tag you read")
    symptom = p.get("symptom") or ""
    if symptom not in SYMPTOMS:
        return _refuse(state, f"Unknown symptom {symptom!r}: choose one of {', '.join(SYMPTOMS)}")
    warranty = ((srv.get("inventory") or {}).get("warranty") or {})
    if warranty.get("status") not in (None, "active"):
        return _refuse(state, f"Support entitlement for {tag} is {warranty.get('status')}: renew the contract before opening a case")
    sup = m.state_support(state)
    if any(c["asset_id"] == srv["id"] and c["symptom"] == symptom and c["status"] != "closed" for c in sup["cases"]):
        return _refuse(state, f"There is already an open {symptom} case for {srv.get('hostname')}")
    n = len(sup["cases"]) + 1
    case_id = f"SR{int(m.part_serial(tag, symptom, str(n))[2:10], 16) % 10**9:09d}"
    sev = "Sev1" if srv.get("power_state") != "on" else "Sev2" if any(v != "healthy" for v in (srv.get("components") or {}).values()) else "Sev3"
    case = {"id": case_id, "asset_id": srv["id"], "hostname": srv.get("hostname"), "service_tag": srv.get("service_tag"),
            "symptom": symptom, "severity": sev, "status": "open", "opened_seq": m.next_seq(state), "history": [], "diagnostics": None,
            "dispatch": None, "prechecks": None, "replacement": None, "postchecks": None, "note": str(p.get("note") or "")[:300]}
    case["history"].append({"seq": case["opened_seq"], "status": "open"})
    sup["cases"].append(case)
    _event(state, f"Support case {case_id} opened for {srv['id']} ({symptom})", "info")
    return {"ok": True, "message": f"Case {case_id} opened ({sev})", "case": case}


def _attach(state: dict, p: dict) -> dict:
    case = _case(state, p.get("case_id") or "")
    if not case:
        return _refuse(state, f"Case {p.get('case_id')} not found")
    if case["status"] != "open":
        return _refuse(state, f"Diagnostics are attached while the case is open (case is {case['status']})")
    srv = _server(state, {"asset_id": case["asset_id"]})
    runs = m.srv_support(srv)["epsa_runs"]
    suites, _ = SYMPTOMS[case["symptom"]]
    run = next((r for r in runs if r["id"] == p.get("run_id")), None) if p.get("run_id") else \
        next((r for r in runs if r["suite"] in suites), None)
    if run is None:
        need = " or ".join(sorted(s for s in suites if s not in ("Burn-In",)))
        return _refuse(state, f"No ePSA report for {case['hostname']} covers a {case['symptom']} case: run the {need} suite first")
    if run["suite"] not in suites:
        return _refuse(state, f"Report {run['id']} ({run['suite']}) does not cover a {case['symptom']} case: support needs {' or '.join(sorted(suites))}")
    case["diagnostics"] = {"run_id": run["id"], "suite": run["suite"], "result": run["result"], "findings": run["findings"],
                           "attached_seq": m.next_seq(state)}
    case["status"] = "diagnostics_attached"
    case["history"].append({"seq": case["diagnostics"]["attached_seq"], "status": case["status"]})
    _event(state, f"Case {case['id']}: diagnostics {run['id']} attached ({run['result']})")
    return {"ok": True, "message": f"Report {run['id']} attached", "case": case}


def _dispatch(state: dict, p: dict) -> dict:
    case = _case(state, p.get("case_id") or "")
    if not case:
        return _refuse(state, f"Case {p.get('case_id')} not found")
    if case["status"] != "diagnostics_attached":
        why = "attach the ePSA report first" if case["status"] == "open" else f"the case is already {case['status']}"
        return _refuse(state, f"A part cannot be dispatched yet: {why}")
    srv = _server(state, {"asset_id": case["asset_id"]})
    pid = p.get("part_id") or ""
    part = m.ensure_parts(srv).get(pid)
    if part is None:
        return _refuse(state, f"Part {pid!r} is not in the inventory of {case['hostname']}")
    _, kinds = SYMPTOMS[case["symptom"]]
    if part["kind"] not in kinds:
        return _refuse(state, f"{pid} is a {part['kind']}: this {case['symptom']} case can only dispatch {', '.join(sorted(kinds))} parts")
    finding = next((f for f in case["diagnostics"]["findings"] if f.get("part") == pid), None)
    if finding is None:
        return _refuse(state, f"The attached report shows no fault on {pid}: support will not dispatch a part the diagnostics do not condemn")
    if finding["status"] != "FAIL":
        return _refuse(state, f"The report only warns about {pid} ({finding['detail']}): a part is dispatched on a FAIL finding")
    if finding.get("serial") != part["serial"]:
        return _refuse(state, f"The attached report tested serial {finding.get('serial')} but {pid} now carries {part['serial']}: rerun the diagnostics")
    if m.part_health(srv, part)[0] == "healthy":
        return _refuse(state, f"{pid} reads healthy now: rerun the diagnostics before dispatching")
    case["dispatch"] = {"part_id": pid, "kind": part["kind"], "part_number": part["part_number"], "ship_serial": m.part_serial(
        srv.get("service_tag") or srv["id"], pid, case["id"]), "status": "shipped", "seq": m.next_seq(state),
        "old_serial": part["serial"]}
    case["status"] = "part_dispatched"
    case["history"].append({"seq": case["dispatch"]["seq"], "status": case["status"]})
    _event(state, f"Case {case['id']}: {part['part_number']} dispatched for {pid}")
    return {"ok": True, "message": f"Part for {pid} dispatched (packing-slip serial {case['dispatch']['ship_serial']})", "case": case}


def _receive(state: dict, p: dict) -> dict:
    case = _case(state, p.get("case_id") or "")
    if not case:
        return _refuse(state, f"Case {p.get('case_id')} not found")
    if case["status"] != "part_dispatched":
        return _refuse(state, "There is no dispatched part waiting to be received on this case" if case["status"] in CASE_STATES[:2]
                       else f"The part was already received (case is {case['status']})")
    d = case["dispatch"]
    if str(p.get("serial") or "").strip().upper() != d["ship_serial"].upper():
        return _refuse(state, "The serial on the part label does not match the packing slip: do not install it, report a wrong or DOA part")
    if str(p.get("part_number") or d["part_number"]).strip() != d["part_number"]:
        return _refuse(state, f"The part number does not match the dispatch ({d['part_number']})")
    d["status"] = "received"
    case["status"] = "part_received"
    case["history"].append({"seq": m.next_seq(state), "status": case["status"]})
    return {"ok": True, "message": "Part received and matched to the packing slip", "case": case}


def _prechecks(state: dict, p: dict) -> dict:
    case = _case(state, p.get("case_id") or "")
    if not case:
        return _refuse(state, f"Case {p.get('case_id')} not found")
    if not case_at_least(case, "part_received"):
        return _refuse(state, "Field-visit prechecks come after the part has been received")
    if case_at_least(case, "prechecks_done"):
        return _refuse(state, f"Prechecks are already done (case is {case['status']})")
    srv = _server(state, {"asset_id": case["asset_id"]})
    d = case["dispatch"]
    part = m.ensure_parts(srv)[d["part_id"]]
    m.sync_components(srv)
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    tag = str(p.get("service_tag") or "").strip().upper()
    add("chassis service tag", tag == str(srv.get("service_tag") or "").upper(),
        "the tag you read matches the case" if tag == str(srv.get("service_tag") or "").upper()
        else "the service tag you read from the chassis does not match the case: wrong server")
    add("part on site", d["status"] == "received", "dispatched part received" if d["status"] == "received" else "part not received")
    still = m.part_health(srv, part)[0] != "healthy"
    add("fault still present", still, f"{part['id']} is still faulty" if still else f"{part['id']} reads healthy: nothing to replace")
    kind = part["kind"]
    parts = m.ensure_parts(srv)
    if kind == "psu":
        others = [x for x in parts.values() if x["kind"] == "psu" and x["id"] != part["id"]]
        ok = bool(others) and all(m.part_health(srv, o)[0] == "healthy" for o in others) and srv.get("power_state") == "on"
        add("redundant supply carrying the load", ok, "the other power supply is healthy and the host is up" if ok
            else "no healthy second supply: pulling this one would take the server down")
    elif kind == "fan":
        bad = [x["id"] for x in parts.values() if x["kind"] == "fan" and m.part_health(srv, x)[0] == "failed"]
        inlet = float(((srv.get("bmc") or {}).get("sensors") or {}).get("inlet_c") or 22)
        ok = len(bad) <= 1 and inlet < 30
        add("airflow margin for a hot swap", ok, f"{len(bad)} failed fan(s), inlet {inlet} C" if ok
            else f"{len(bad)} failed fan(s) and inlet {inlet} C: shut the host down before swapping")
    elif kind == "disk":
        raid = srv.get("raid") or {}
        vd = next((v for v in raid.get("virtual_disks") or [] if part["id"] in (v.get("members") or [])), None)
        others_bad = [x for x in (vd or {}).get("members") or [] if x != part["id"] and
                      next((d2 for d2 in raid.get("physical_disks") or [] if d2["id"] == x), {}).get("status") not in ("online", "hotspare")]
        add("array can survive the swap", vd is not None and not others_bad,
            "every other member of the set is online" if vd is not None and not others_bad
            else f"another member is not online ({', '.join(others_bad) or 'drive is not in an array'}): escalate before touching the drive")
        add("correct drive", m.part_health(srv, part)[0] == "failed", f"{part['id']} is the failed member" if still else "this drive is not failed")
    else:  # dimm, nic: not hot swap
        ok = srv.get("power_state") == "off"
        add("host shut down", ok, f"{srv.get('hostname')} is powered off" if ok
            else f"{part['id']} is not hot-swappable: shut down {srv.get('hostname')} from the BMC before the visit")
    case["prechecks"] = {"seq": m.next_seq(state), "checks": checks, "passed": all(c["ok"] for c in checks)}
    if not case["prechecks"]["passed"]:
        bad = "; ".join(c["detail"] for c in checks if not c["ok"])
        return _refuse(state, f"Prechecks failed: {bad}", checks=checks, case=case)
    case["status"] = "prechecks_done"
    case["history"].append({"seq": case["prechecks"]["seq"], "status": case["status"]})
    return {"ok": True, "message": "Prechecks passed: cleared for the replacement", "checks": checks, "case": case}


def _replace(state: dict, p: dict) -> dict:
    case = _case(state, p.get("case_id") or "")
    if not case:
        return _refuse(state, f"Case {p.get('case_id')} not found")
    if case["status"] != "prechecks_done":
        why = {"open": "attach diagnostics and get a part dispatched first", "diagnostics_attached": "no part has been dispatched",
               "part_dispatched": "receive and match the part, then run the prechecks", "part_received": "run the field-visit prechecks first"}.get(
            case["status"], f"the case is {case['status']}")
        return _refuse(state, f"Replacement is refused: {why}")
    srv = _server(state, {"asset_id": case["asset_id"]})
    d = case["dispatch"]
    pid = p.get("part_id") or ""
    if pid != d["part_id"]:
        return _refuse(state, f"The case dispatched a part for {d['part_id']}, not {pid or 'this slot'}: you are at the wrong slot")
    parts = m.ensure_parts(srv)
    part = parts[pid]
    if str(p.get("removed_serial") or "").strip().upper() != part["serial"].upper():
        return _refuse(state, f"The serial on the part you pulled does not match what the iDRAC lists for {pid} ({part['serial']}): wrong part removed")
    sm = srv.get("service_mode") or {}
    if not part["hot_swap"]:
        if srv.get("power_state") != "off":
            return _refuse(state, f"{pid} is not hot-swappable: {srv.get('hostname')} must be powered off")
        if not ((srv.get("motherboard") or {}).get("cover_open") or sm.get("cover_open")):
            return _refuse(state, "Open the chassis cover (service mode) before replacing an internal part")
    elif part["kind"] == "psu":
        others = [x for x in parts.values() if x["kind"] == "psu" and x["id"] != pid]
        if not others or not all(m.part_health(srv, o)[0] == "healthy" for o in others):
            return _refuse(state, "The other power supply is not healthy: hot-swapping now would drop the server")
    old = part["serial"]
    seq = m.next_seq(state)
    part.update(serial=d["ship_serial"], part_number=d["part_number"], origin=case["id"], installed_seq=seq,
                fw=m.SHIPPED_FW.get(part["kind"], part.get("fw")), health="healthy")
    m.mark_part_healthy(srv, part)
    m.sync_components(srv)
    if not part["hot_swap"]:
        srv.setdefault("bios", {})["post_state"] = "idle"  # host was down: POST has to be seen again
    hist = srv.setdefault("inventory", {}).setdefault("replacement_history", [])
    from . import datacenter_engine as eng
    hist.insert(0, {"time": eng._now_iso(), "part": pid, "action": "replace", "old_serial": old, "new_serial": part["serial"], "case": case["id"]})
    srv["support"]["replaced_seq"] = seq
    case["replacement"] = {"part_id": pid, "old_serial": old, "new_serial": part["serial"], "seq": seq}
    case["status"] = "part_replaced"
    case["history"].append({"seq": seq, "status": case["status"]})
    d["status"] = "installed"
    _sel(srv, "info", f"{pid} replaced under case {case['id']}: serial {old} -> {part['serial']}")
    _event(state, f"Case {case['id']}: {pid} replaced on {srv['id']}", "success")
    eng._recompute_facility(state)
    return {"ok": True, "message": f"{pid} replaced ({old} -> {part['serial']})", "case": case, "_asset": srv["id"]}


def _clear_sel(state: dict, p: dict) -> dict:
    srv = _server(state, p)
    if not srv:
        return _refuse(state, f"Asset {p.get('asset_id')} not found")
    authed = ((srv.get("bmc") or {}).get("session") or {}).get("authenticated")
    cart = m.state_support(state).get("crash_cart_asset") == srv["id"]
    if not (authed or cart):
        return _refuse(state, "Clearing the System Event Log needs an iDRAC session (bmc_login) or the crash cart")
    bmc = srv["bmc"]
    ssup = m.srv_support(srv)
    ssup.setdefault("sel_archive", []).extend(bmc.get("sel") or [])
    bmc["sel"] = []
    _sel(srv, "info", "System Event Log cleared by the technician")
    ssup["sel_cleared_seq"] = m.next_seq(state)
    return {"ok": True, "message": "SEL cleared (entries archived)", "bmc": bmc}


def evaluate_postchecks(state: dict, srv: dict, case: dict) -> list[dict]:
    rep = case["replacement"]
    part = m.ensure_parts(srv)[rep["part_id"]]
    ssup = m.srv_support(srv)
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    add("host powered on", srv.get("power_state") == "on", "host is up" if srv.get("power_state") == "on" else "host is still powered off")
    if part["hot_swap"]:
        add("POST", True, "not required: a hot-swap part, the host never stopped")
    else:
        ok = (srv.get("bios") or {}).get("post_state") == "os"
        add("POST", ok, "POST reached the OS with the new part" if ok else "run POST (BIOS tab) and confirm it reaches the OS")
    sm = srv.get("service_mode") or {}
    closed = not (sm.get("cover_open") or (srv.get("motherboard") or {}).get("cover_open") or sm.get("rails_extended"))
    add("chassis closed", closed, "cover closed and rails retracted" if closed else "close the cover and retract the rails")
    scope = SYMPTOMS[case["symptom"]][0]
    runs = [r for r in ssup["epsa_runs"] if r["suite"] in scope and r["seq"] > rep["seq"]]
    latest = runs[0] if runs else None
    add("ePSA after the repair", bool(latest and latest["result"] == "PASS"),
        f"{latest['id']} PASS" if latest and latest["result"] == "PASS" else
        (f"{latest['id']} reported {latest['result']}: " + "; ".join(f['detail'] for f in latest['findings']) if latest
         else "run the diagnostics again after the replacement"))
    low = m.below_baseline(srv)
    add("firmware level", not low, "BIOS, iDRAC, RAID and NIC are at or above the fleet baseline" if not low
        else "below baseline: " + ", ".join(f"{x['component']} {x['current']} (need {x['baseline']})" for x in low))
    bad = [v.get("id") for v in (srv.get("raid") or {}).get("virtual_disks") or [] if v.get("status") != "optimal"]
    add("RAID health", not bad, "every virtual disk is optimal" if not bad else f"{', '.join(bad)} not optimal yet")
    stale = [e for e in (srv.get("bmc") or {}).get("sel") or [] if e.get("severity") in ("warning", "critical")]
    cleared = int(ssup.get("sel_cleared_seq") or 0) > rep["seq"]
    add("iDRAC SEL", cleared and not stale, "SEL cleared after the repair" if cleared and not stale
        else "clear the System Event Log after the repair so old fault entries do not linger")
    return checks


def _postchecks(state: dict, p: dict) -> dict:
    case = _case(state, p.get("case_id") or "")
    if not case:
        return _refuse(state, f"Case {p.get('case_id')} not found")
    if case["status"] != "part_replaced":
        return _refuse(state, "Post-checks run after the part has been replaced" if not case_at_least(case, "part_replaced")
                       else f"Post-checks are already recorded (case is {case['status']})")
    srv = _server(state, {"asset_id": case["asset_id"]})
    checks = evaluate_postchecks(state, srv, case)
    case["postchecks"] = {"seq": m.next_seq(state), "checks": checks, "passed": all(c["ok"] for c in checks)}
    if not case["postchecks"]["passed"]:
        return _refuse(state, "Post-checks failed: " + "; ".join(c["detail"] for c in checks if not c["ok"]), checks=checks, case=case)
    case["status"] = "postchecks_passed"
    case["history"].append({"seq": case["postchecks"]["seq"], "status": case["status"]})
    return {"ok": True, "message": "Post-checks passed", "checks": checks, "case": case}


def _close(state: dict, p: dict) -> dict:
    case = _case(state, p.get("case_id") or "")
    if not case:
        return _refuse(state, f"Case {p.get('case_id')} not found")
    if case["status"] == "closed":
        return _refuse(state, "The case is already closed")
    if case["status"] != "postchecks_passed":
        return _refuse(state, "A case closes only after the post-checks pass")
    note = str(p.get("resolution") or "").strip()
    if len(note) < 10:
        return _refuse(state, "Add a resolution note (at least 10 characters) describing what was replaced and verified")
    srv = _server(state, {"asset_id": case["asset_id"]})
    rep = case["replacement"]
    rec = next((r for r in m.cmdb_parts(srv) if r.get("part_id") == rep["part_id"]), None)
    if rec is None or rec.get("serial") != rep["new_serial"]:
        return _refuse(state, f"The CMDB still lists serial {rec.get('serial') if rec else 'nothing'} for {rep['part_id']}: reconcile the inventory (support_cmdb_sync) before closing")
    case["status"] = "closed"
    case["resolution"] = note[:300]
    case["history"].append({"seq": m.next_seq(state), "status": "closed"})
    _event(state, f"Case {case['id']} closed", "success")
    return {"ok": True, "message": f"Case {case['id']} closed", "case": case}


# ── firmware ────────────────────────────────────────────────────────────────

def _update_fw(state: dict, p: dict) -> dict:
    srv = _server(state, p)
    if not srv:
        return _refuse(state, f"Asset {p.get('asset_id')} not found")
    component = str(p.get("component") or "").upper()
    version = str(p.get("version") or "")
    method = p.get("method") or "idrac"
    why = m.check_firmware_update(state, srv, component, version, method, bool(p.get("allow_downgrade")))
    if why:
        return _refuse(state, why)
    entry = m.apply_firmware_update(state, srv, component, version, method)
    _sel(srv, "info", f"Firmware update {component} {entry['from']} -> {version} complete ({method})")
    _event(state, f"{component} firmware on {srv['id']}: {entry['from']} -> {version}", "success")
    return {"ok": True, "message": f"{component} updated to {version}", "update": entry, "_asset": srv["id"]}


# ── iDRAC network, crash cart, reachability ─────────────────────────────────

def _crash_cart(state: dict, p: dict) -> dict:
    srv = _server(state, p)
    if not srv:
        return _refuse(state, f"Asset {p.get('asset_id')} not found")
    sup = m.state_support(state)
    op = p.get("op") or "connect"
    if op == "disconnect":
        if sup.get("crash_cart_asset") == srv["id"]:
            sup.pop("crash_cart_asset", None)
        return {"ok": True, "message": "Crash cart disconnected"}
    if op != "connect":
        return _refuse(state, f"Unknown crash-cart operation {op}")
    if srv.get("power_state") != "on":
        return _refuse(state, f"Power {srv.get('hostname')} on: the iDRAC settings screen (F2 at POST) needs the host to boot")
    sup["crash_cart_asset"] = srv["id"]
    sup["crash_cart_seq"] = m.next_seq(state)
    net = dict((srv.get("bmc") or {}).get("network") or {})
    return {"ok": True, "message": f"Crash cart connected to {srv.get('hostname')}: iDRAC settings visible (F2)", "idrac_settings": net}


def _idrac_settings(state: dict, p: dict) -> dict:
    srv = _server(state, p)
    if not srv:
        return _refuse(state, f"Asset {p.get('asset_id')} not found")
    sup = m.state_support(state)
    cart = sup.get("crash_cart_asset") == srv["id"]
    authed = ((srv.get("bmc") or {}).get("session") or {}).get("authenticated")
    reach = m.bmc_reachability(state, srv)
    if not cart and not (authed and reach["reachable"]):
        return _refuse(state, ("The iDRAC cannot be configured over the network right now ("
                               + "; ".join(c["detail"] for c in reach["checks"] if not c["ok"]) + "): connect the crash cart and use the iDRAC settings screen")
                       if not reach["reachable"] else "Sign in to the iDRAC first (bmc_login), or use the crash cart")
    bmc = srv.setdefault("bmc", {})
    net = dict(bmc.get("network") or {})
    for k in ("ipv4", "netmask", "gateway", "vlan", "mode"):
        if p.get(k) is not None:
            net[k] = p[k]
    err = m.validate_net(net.get("ipv4"), net.get("netmask"), net.get("gateway"), net.get("vlan"), net.get("mode"))
    if err:
        return _refuse(state, f"iDRAC rejected the settings: {err}")
    bmc["network"] = {**(bmc.get("network") or {}), **net, "vlan": int(net["vlan"])}
    m.srv_support(srv)["net_changed_seq"] = m.next_seq(state)
    _sel(srv, "info", "iDRAC network settings changed" + (" at the crash cart" if cart else " over the network"))
    _event(state, f"iDRAC network updated on {srv['id']}")
    note = ""
    if not cart and not m.bmc_reachability(state, srv)["reachable"]:
        bmc["session"] = {"authenticated": False, "user": None}
        note = " The new settings are not reachable from the jump host: your session dropped."
    return {"ok": True, "message": "iDRAC network settings applied." + note, "bmc": bmc, "_asset": srv["id"]}


def _bmc_probe(state: dict, p: dict) -> dict:
    srv = _server(state, p)
    if not srv:
        return _refuse(state, f"Asset {p.get('asset_id')} not found")
    res = m.bmc_reachability(state, srv)
    ssup = m.srv_support(srv)
    probe = {"seq": m.next_seq(state), "reachable": res["reachable"], "checks": res["checks"], "ip": srv["bmc"]["network"].get("ipv4")}
    ssup["probes"].insert(0, probe)
    del ssup["probes"][20:]
    return {"ok": True, "message": f"iDRAC {probe['ip']} is {'reachable' if res['reachable'] else 'NOT reachable'} from the jump host",
            "probe": probe, "from": res["from"]}


def _bmc_reset(state: dict, p: dict) -> dict:
    srv = _server(state, p)
    if not srv:
        return _refuse(state, f"Asset {p.get('asset_id')} not found")
    sup = m.state_support(state)
    ssup = m.srv_support(srv)
    cart = sup.get("crash_cart_asset") == srv["id"]
    if not cart and ssup.get("bmc_state") == "hung":
        return _refuse(state, "The iDRAC is hung and the network is dead: reset it from the crash cart (iDRAC settings, reset)")
    if not cart and not ((srv.get("bmc") or {}).get("session") or {}).get("authenticated"):
        return _refuse(state, "Sign in to the iDRAC or use the crash cart to reset it")
    ssup["bmc_state"] = "ok"
    srv["bmc"]["session"] = {"authenticated": False, "user": None}
    ssup["bmc_reset_seq"] = m.next_seq(state)
    _sel(srv, "info", "iDRAC reset (host not affected)")
    _event(state, f"iDRAC reset on {srv['id']}")
    return {"ok": True, "message": "iDRAC reset: the host kept running", "_asset": srv["id"]}


# ── CMDB ────────────────────────────────────────────────────────────────────

def _cmdb_audit(state: dict, p: dict) -> dict:
    rows = []
    for s in state.get("servers") or []:
        m.sync_components(s)
        for d in m.cmdb_drift(state, s):
            rows.append({"asset_id": s["id"], "hostname": s.get("hostname"), **d})
    sup = m.state_support(state)
    sup["cmdb_audit_seq"] = m.next_seq(state)
    sup["cmdb_audit_rows"] = len(rows)
    return {"ok": True, "message": f"CMDB audit: {len(rows)} difference(s) between the iDRAC inventories and the CMDB", "drift": rows}


def _cmdb_sync(state: dict, p: dict) -> dict:
    srv = _server(state, p)
    if not srv:
        return _refuse(state, f"Asset {p.get('asset_id')} not found")
    reach = m.bmc_reachability(state, srv)
    if not reach["reachable"]:
        return _refuse(state, f"Inventory cannot be collected from {srv.get('hostname')}: its iDRAC is not reachable ("
                       + "; ".join(c["detail"] for c in reach["checks"] if not c["ok"]) + ")")
    drift = m.cmdb_drift(state, srv)
    wanted = set(p.get("part_ids") or [d["part_id"] for d in drift])
    if not drift:
        return _refuse(state, f"The CMDB record for {srv.get('hostname')} already matches its iDRAC inventory")
    parts = m.ensure_parts(srv)
    recs = m.cmdb_parts(srv)
    inv = srv["inventory"]
    from . import datacenter_engine as eng
    changed = []
    for d in drift:
        pid = d["part_id"]
        if pid not in wanted:
            continue
        if d["type"] == "not_discovered":
            if not p.get("confirm_removed"):
                return _refuse(state, f"{pid} is in the CMDB but the iDRAC does not see it: confirm_removed to retire the record")
            inv["parts"] = [r for r in recs if r.get("part_id") != pid]
            recs = inv["parts"]
        elif d["type"] == "service_tag_mismatch":
            inv["recorded_service_tag"] = srv.get("service_tag")
        else:
            part = parts[pid]
            rec = next((r for r in recs if r.get("part_id") == pid), None)
            new = {"part_id": pid, "kind": part["kind"], "serial": part["serial"], "part_number": part["part_number"], "fw": part.get("fw")}
            if rec is None:
                recs.append(new)
            else:
                rec.update(new)
            hist = inv.setdefault("replacement_history", [])
            if d["type"] == "serial_mismatch" and not any(h.get("new_serial") == part["serial"] for h in hist):
                hist.insert(0, {"time": eng._now_iso(), "part": pid, "action": "reconciled", "old_serial": d["cmdb"],
                                "new_serial": part["serial"], "case": None})
        changed.append(pid)
    if not changed:
        return _refuse(state, "None of the requested parts differs from the CMDB")
    m.srv_support(srv)["cmdb_synced_seq"] = m.next_seq(state)
    _event(state, f"CMDB reconciled for {srv['id']}: {', '.join(changed)}")
    return {"ok": True, "message": f"CMDB updated: {', '.join(changed)}", "changed": changed, "_asset": srv["id"]}


_HANDLERS = {
    "support_run_epsa": _run_epsa, "support_open_case": _open_case, "support_attach_diagnostics": _attach,
    "support_dispatch_part": _dispatch, "support_receive_part": _receive, "support_prechecks": _prechecks,
    "support_replace_part": _replace, "support_postchecks": _postchecks, "support_clear_sel": _clear_sel,
    "support_close_case": _close, "support_update_firmware": _update_fw, "support_crash_cart": _crash_cart,
    "support_idrac_settings": _idrac_settings, "support_bmc_probe": _bmc_probe, "support_bmc_reset": _bmc_reset,
    "support_cmdb_audit": _cmdb_audit, "support_cmdb_sync": _cmdb_sync,
}
