"""Console actions added for the graded GCP labs (firewall edit, disk resize, SSH/IAP, scheduling, service account,
bucket policy, routes, Cloud NAT, health checks, Connectivity Tests, alert policies).

`apply(state, action, payload)` mutates the engine state and returns a result dict, or None when the action is not
one of these. The caller (gcp_engine.apply_action) records the event and persists the session. Every action works
like its real counterpart: it refuses what the platform refuses (shrinking a disk, changing the service account of a
running VM) and never clears a lab fault as a side effect; faults are repaired only by changing the configuration.
"""

from __future__ import annotations

from . import gcp_model as gm

def _listify(raw) -> list[str]:
    if isinstance(raw, str):
        return [t.strip() for t in raw.replace(",", " ").split() if t.strip()]
    if isinstance(raw, list):
        return [str(t).strip() for t in raw if str(t).strip()]
    return []


def _inst(state: dict, name: str | None) -> dict | None:
    return next((i for i in state.get("instances") or [] if i.get("name") == name or i.get("id") == name), None)


def _bucket(state: dict, name: str | None) -> dict | None:
    return next((b for b in state.get("buckets") or [] if b.get("name") == name), None)


def apply(state: dict, action: str, p: dict) -> dict | None:  # noqa: C901 - one flat dispatch table by design
    fn = _HANDLERS.get(action)
    if fn is None:
        from . import gcp_actions2
        fn = gcp_actions2.HANDLERS.get(action)
    if fn is None:
        return None
    try:
        return fn(state, p)
    except (ValueError, KeyError, TypeError) as exc:
        return {"ok": False, "error": f"Invalid request: {exc}"}


def _update_firewall_rule(state, p):
    rule = next((f for f in state.get("firewall_rules") or [] if f.get("name") == (p.get("name") or p.get("rule_id")) or f.get("id") == p.get("rule_id")), None)
    if not rule:
        return {"ok": False, "error": "Firewall rule not found"}
    if rule.get("system"):
        return {"ok": False, "error": f"'{rule['name']}' is a default rule and cannot be modified"}
    if "priority" in p and p["priority"] not in (None, ""):
        pr = int(p["priority"])
        if not 0 <= pr <= 65535:
            return {"ok": False, "error": "Priority must be between 0 and 65535"}
        rule["priority"] = pr
    if "disabled" in p:
        rule["disabled"] = bool(p["disabled"])
    for key in ("source_ranges", "destination_ranges", "target_tags"):
        if key in p:
            rule[key] = _listify(p[key])
    if p.get("protocols"):
        rule["protocols"] = str(p["protocols"])
    if p.get("action"):
        rule["action"] = str(p["action"]).upper()
    return {"ok": True, "message": f"Updated firewall rule {rule['name']}", "rule": rule}


def _resize_disk(state, p):
    disk = next((d for d in state.get("disks") or [] if d.get("name") == (p.get("disk_name") or p.get("name")) or d.get("id") == p.get("disk_id")), None)
    if not disk:
        return {"ok": False, "error": "Disk not found"}
    new = int(p.get("size_gb") or 0)
    if new <= disk["size_gb"]:
        return {"ok": False, "error": f"New size {new} GB must be larger than the current {disk['size_gb']} GB; persistent disks cannot be shrunk"}
    disk["size_gb"] = new
    disk["resized_seq"] = gm.tick(state)
    return {"ok": True, "message": f"Resized {disk['name']} to {new} GB. Grow the partition and filesystem inside the VM to use the new space."}


def _ssh_exec(state, p):
    inst = _inst(state, p.get("instance_name") or p.get("name"))
    if not inst:
        return {"ok": False, "error": "Instance not found"}
    via_iap = bool(p.get("via_iap"))
    member = p.get("as_member") or f"user:{(state.get('session') or {}).get('user') or 'admin@fixitlab.io'}"
    ok, why = gm.ssh_check(state, inst, source_ip=state.get("client_ip") or gm.CORP_CLIENT_IP, via_iap=via_iap, member=member)
    command = (p.get("command") or "").strip()
    rec = {"instance": inst["name"], "via_iap": via_iap, "as": member, "command": command, "connected": ok}
    if not ok:
        gm.evidence(state, "ssh", ok=False, output="", rc=255, error=why, **rec)
        return {"ok": False, "error": why, "stdout": "", "rc": 255}
    rc, out = gm.guest_exec(state, inst, command)
    gm.evidence(state, "ssh", ok=rc == 0, output=out, rc=rc, error="", **rec)
    return {"ok": True, "message": out or "(no output)", "stdout": out, "rc": rc}


def _set_scheduling(state, p):
    inst = _inst(state, p.get("instance_name") or p.get("name"))
    if not inst:
        return {"ok": False, "error": "Instance not found"}
    sch = inst.setdefault("scheduling", {"provisioning_model": "STANDARD", "automatic_restart": True, "on_host_maintenance": "MIGRATE"})
    model = (p.get("provisioning_model") or sch["provisioning_model"]).upper()
    if model not in ("STANDARD", "SPOT"):
        return {"ok": False, "error": "provisioning-model must be STANDARD or SPOT"}
    if model != sch["provisioning_model"] and inst.get("status") != "TERMINATED":
        return {"ok": False, "error": "Stop the instance before changing its provisioning model"}
    restart = sch["automatic_restart"] if "automatic_restart" not in p else bool(p["automatic_restart"])
    maint = (p.get("on_host_maintenance") or sch["on_host_maintenance"]).upper()
    if model == "SPOT" and (restart or maint != "TERMINATE"):
        return {"ok": False, "error": "Spot VMs cannot be automatically restarted or live-migrated: use --no-restart-on-failure and --maintenance-policy=TERMINATE"}
    sch.update(provisioning_model=model, automatic_restart=restart, on_host_maintenance=maint)
    return {"ok": True, "message": f"Updated scheduling of {inst['name']}: {model}, restart-on-failure={restart}, maintenance={maint}"}


def _set_service_account(state, p):
    inst = _inst(state, p.get("instance_name") or p.get("name"))
    if not inst:
        return {"ok": False, "error": "Instance not found"}
    if inst.get("status") != "TERMINATED":
        return {"ok": False, "error": "Stop the instance before changing its service account or access scopes"}
    if p.get("service_account"):
        if not any(s["email"] == p["service_account"] for s in state.get("service_accounts") or []):
            return {"ok": False, "error": f"Service account {p['service_account']} not found"}
        inst["service_account"] = p["service_account"]
    if "scopes" in p:
        scopes = _listify(p["scopes"])
        inst["scopes"] = scopes
    return {"ok": True, "message": f"Updated service account of {inst['name']}: {inst.get('service_account')} scopes={inst.get('scopes')}"}


def _bucket_iam(add: bool):
    def run(state, p):
        b = _bucket(state, p.get("bucket"))
        if not b:
            return {"ok": False, "error": "Bucket not found"}
        member, role = (p.get("member") or "").strip(), (p.get("role") or "").strip()
        if not member or role not in gm.ROLE_PERMISSIONS:
            return {"ok": False, "error": "A member and a known role are required"}
        iam = b.setdefault("iam", [])
        if add:
            if b.get("public_access_prevention") == "enforced" and member in gm.PUBLIC_MEMBERS:
                return {"ok": False, "error": "Public access prevention is enforced: allUsers and allAuthenticatedUsers cannot be granted access"}
            if not any(x["member"] == member and x["role"] == role for x in iam):
                iam.append({"member": member, "role": role})
            return {"ok": True, "message": f"Granted {role} to {member} on gs://{b['name']}"}
        before = len(iam)
        b["iam"] = [x for x in iam if not (x["member"] == member and x["role"] == role)]
        if len(b["iam"]) == before:
            return {"ok": False, "error": "Binding not found"}
        return {"ok": True, "message": f"Removed {role} from {member} on gs://{b['name']}"}
    return run


def _bucket_flag(key):
    def run(state, p):
        b = _bucket(state, p.get("bucket") or p.get("name"))
        if not b:
            return {"ok": False, "error": "Bucket not found"}
        if key == "uniform_access":
            b["uniform_access"] = bool(p.get("enabled", True))
            return {"ok": True, "message": f"Uniform bucket-level access {'enabled' if b['uniform_access'] else 'disabled'} on gs://{b['name']}"}
        val = "enforced" if str(p.get("value", "enforced")).lower() == "enforced" else "inherited"
        b["public_access_prevention"] = val
        return {"ok": True, "message": f"Public access prevention is {val} on gs://{b['name']}"}
    return run


def _create_route(state, p):
    name = (p.get("name") or "").strip()
    if not name or any(r["name"] == name for r in state.get("routes") or []):
        return {"ok": False, "error": "A new route name is required"}
    route = {"name": name, "network": p.get("network") or (state.get("networks") or [{}])[0].get("name"),
             "dest": p.get("dest") or "0.0.0.0/0", "next_hop": p.get("next_hop") or "default-internet-gateway",
             "priority": int(p.get("priority") or 1000), "tags": _listify(p.get("tags"))}
    state.setdefault("routes", []).append(route)
    return {"ok": True, "message": f"Created route {name}", "route": route}


def _delete_route(state, p):
    route = next((r for r in state.get("routes") or [] if r["name"] == p.get("name")), None)
    if not route:
        return {"ok": False, "error": "Route not found"}
    if route.get("system"):
        return {"ok": False, "error": f"'{route['name']}' is a system-generated route and cannot be deleted"}
    state["routes"] = [r for r in state["routes"] if r["name"] != route["name"]]
    return {"ok": True, "message": f"Deleted route {route['name']}"}


def _create_router(state, p):
    name = (p.get("name") or "").strip()
    if not name or any(r["name"] == name for r in state.get("routers") or []):
        return {"ok": False, "error": "A new router name is required"}
    net = p.get("network") or (state.get("networks") or [{}])[0].get("name")
    if not any(n["name"] == net for n in state.get("networks") or []):
        return {"ok": False, "error": f"VPC network {net} not found"}
    router = {"name": name, "region": p.get("region") or "us-central1", "network": net, "nats": []}
    state.setdefault("routers", []).append(router)
    return {"ok": True, "message": f"Created Cloud Router {name}", "router": router}


def _create_nat(state, p):
    router = next((r for r in state.get("routers") or [] if r["name"] == p.get("router")), None)
    if not router:
        return {"ok": False, "error": "Cloud Router not found: create the router first"}
    name = (p.get("name") or "").strip()
    if not name or any(n["name"] == name for n in router["nats"]):
        return {"ok": False, "error": "A new NAT gateway name is required"}
    subs = _listify(p.get("subnets"))
    mode = "LIST_OF_SUBNETWORKS" if subs else "ALL_SUBNETWORKS_ALL_IP_RANGES"
    nat = {"name": name, "source_subnet_ip_ranges_to_nat": mode, "subnets": subs,
           "nat_ip_allocate_option": "MANUAL_ONLY" if p.get("manual_ips") else "AUTO_ONLY"}
    router["nats"].append(nat)
    return {"ok": True, "message": f"Created Cloud NAT gateway {name} on {router['name']}", "nat": nat}


def _update_health_check(state, p):
    hc = next((h for h in state.get("health_checks") or [] if h["name"] == p.get("name")), None)
    if not hc:
        return {"ok": False, "error": "Health check not found"}
    if p.get("port"):
        hc["port"] = int(p["port"])
    if p.get("path"):
        hc["path"] = str(p["path"])
    return {"ok": True, "message": f"Updated health check {hc['name']}: port {hc['port']} {hc.get('path', '')}"}


def _connectivity_test(state, p):
    """Network Intelligence Center > Connectivity Tests: trace a probe through firewall, routes and NAT."""
    src = p.get("source_instance")
    dest_ip = (p.get("destination_ip") or "").strip()
    try:
        port = int(p.get("destination_port") or 0)
    except ValueError:
        port = 0
    if not dest_ip or not port:
        return {"ok": False, "error": "A destination IP address and port are required"}
    trace: list[str] = []
    if src:
        inst = _inst(state, src)
        if not inst:
            return {"ok": False, "error": f"Source instance {src} not found"}
        from . import gcp_model2 as m2
        peered = m2.peered_reach(state, inst, dest_ip)
        if peered is not None:
            ok, why = peered
            trace = [f"Route: {why}"]
            if ok:
                tgt = next((i for i in state.get("instances") or [] if i.get("internal_ip") == dest_ip), None)
                if tgt:
                    ok, rule = gm.firewall_verdict(state, tgt, direction="INGRESS", remote_ip=inst["internal_ip"], port=port)
                    trace.append(f"Ingress firewall in {tgt['network']} at {tgt['name']}: {'ALLOW' if ok else 'DENY'}" + (f" by rule {rule['name']}" if rule else " (implied deny ingress)"))
                else:
                    ok = False
                    trace.append(f"No instance has address {dest_ip}")
        else:
            ok, trace = gm.egress_check(state, inst, dest_ip, port)
        rec = dict(source=src, destination_ip=dest_ip, port=port, direction="egress")
    else:
        target = next((i for i in state.get("instances") or [] if i.get("internal_ip") == dest_ip or i.get("external_ip") == dest_ip), None)
        if not target:
            return {"ok": False, "error": "Destination IP does not belong to an instance in this project"}
        sip = (p.get("source_ip") or "").strip() or state.get("client_ip") or gm.CORP_CLIENT_IP
        if target.get("status") != "RUNNING":
            ok, trace = False, [f"Destination {target['name']} is {target.get('status')}"]
        else:
            ok, rule = gm.firewall_verdict(state, target, direction="INGRESS", remote_ip=sip, port=port)
            trace = [f"Ingress firewall at {target['name']}: {'ALLOW' if ok else 'DENY'}" + (f" by rule {rule['name']} (priority {rule['priority']})" if rule else " (implied deny ingress)")]
        rec = dict(source=sip, destination_ip=dest_ip, port=port, direction="ingress", target=target["name"])
    verdict = "REACHABLE" if ok else "UNREACHABLE"
    gm.evidence(state, "connectivity_test", verdict=verdict, trace=trace, **rec)
    return {"ok": True, "message": f"{verdict}\n" + "\n".join(trace), "verdict": verdict, "trace": trace}


def _create_channel(state, p):
    addr = (p.get("email") or "").strip()
    name = (p.get("name") or addr).strip()
    if not name or "@" not in addr:
        return {"ok": False, "error": "A display name and a valid email address are required"}
    if any(c["name"] == name for c in state.get("notification_channels") or []):
        return {"ok": False, "error": "Channel already exists"}
    state.setdefault("notification_channels", []).append({"name": name, "type": "email", "address": addr, "enabled": True})
    return {"ok": True, "message": f"Created notification channel {name}"}


def _update_policy(state, p):
    pol = next((a for a in state.get("alert_policies") or [] if a["name"] == p.get("name")), None)
    if not pol:
        return {"ok": False, "error": "Alert policy not found"}
    if "enabled" in p:
        pol["enabled"] = bool(p["enabled"])
    if p.get("threshold") not in (None, ""):
        th = float(p["threshold"])
        pol["threshold"] = th / 100 if th > 1 else th
    if p.get("duration_min") not in (None, ""):
        pol["duration_s"] = int(float(p["duration_min"]) * 60)
    if "channels" in p:
        known = {c["name"] for c in state.get("notification_channels") or []}
        chans = _listify(p["channels"])
        if any(c not in known for c in chans):
            return {"ok": False, "error": "Unknown notification channel"}
        pol["channels"] = chans
    return {"ok": True, "message": f"Updated alert policy {pol['name']}"}


_HANDLERS = {
    "update_firewall_rule": _update_firewall_rule, "resize_disk": _resize_disk, "ssh_exec": _ssh_exec,
    "set_scheduling": _set_scheduling, "set_service_account": _set_service_account,
    "add_bucket_iam": _bucket_iam(True), "remove_bucket_iam": _bucket_iam(False),
    "set_bucket_uniform_access": _bucket_flag("uniform_access"),
    "set_bucket_public_access_prevention": _bucket_flag("pap"),
    "create_route": _create_route, "delete_route": _delete_route, "create_router": _create_router,
    "create_nat": _create_nat, "update_health_check": _update_health_check,
    "connectivity_test": _connectivity_test, "create_notification_channel": _create_channel,
    "update_alert_policy": _update_policy,
}
