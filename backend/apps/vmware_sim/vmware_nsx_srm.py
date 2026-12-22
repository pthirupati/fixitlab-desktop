"""NSX distributed-firewall policy and Site Recovery Manager models for the vSphere labs (physics sessions only).

NSX: an ordered DFW rule table over security groups, evaluated top to bottom with a default rule at the bottom;
`evaluate` is what both the console's Traceflow and the lab graders use, so what the learner sees is what is graded.
SRM: site pairing, per-VM replication with an RPO, protection groups, recovery plans with an ordered start-up
priority, and test recovery in an isolated bubble that never touches production.

Modelled simplifications (stated in the labs' `limitations`; not compared with a real NSX or SRM):
- DFW rules match on security groups / VM names / IPs, services are fixed protocol+port pairs, there is no
  context-aware (App-ID) or identity firewalling, no tagging and no gateway firewall;
- replication is a per-VM RPO setting with an immediate healthy state; there is no data path, no initial-sync time
  and no network mapping or re-IP.
"""

from __future__ import annotations

import ipaddress
import re

from . import vmware_ops

SERVICES = {"ANY": None, "SSH": ("tcp", 22), "HTTP": ("tcp", 80), "HTTPS": ("tcp", 443), "MySQL": ("tcp", 3306), "RDP": ("tcp", 3389)}
ACTIONS = ("ALLOW", "DROP", "REJECT")
DEFAULT_RULE_ID = "rule-default"


def _vm(state: dict, name: str) -> dict:
    return next((v for v in state.get("vms", []) if v.get("name") == name), {})


# ── NSX ─────────────────────────────────────────────────────────────────────

def seed_nsx(state: dict, *, default_action: str, rules: list[dict]) -> None:
    nsx = state.setdefault("nsx", {})
    nsx.update(
        enabled=True, dfw_enabled=True, microseg_missing=False,
        groups=[{"id": "grp-web", "name": "Web-Tier", "members": ["web-prod-01"]},
                {"id": "grp-app", "name": "App-Tier", "members": ["api-prod-01"]},
                {"id": "grp-db", "name": "DB-Tier", "members": ["db-prod-01"]},
                {"id": "grp-mgmt", "name": "Mgmt-Jump", "members": ["monitor-prod-01"]}],
        services=sorted(SERVICES),
        firewall_rules=rules + [{"id": DEFAULT_RULE_ID, "name": "Default Layer3 Rule", "sources": ["any"], "destinations": ["any"],
                                 "services": ["ANY"], "action": default_action, "applied_to": "DFW", "enabled": True, "default": True}],
        seq=len(rules) + 1,
    )


def _vm_matches(nsx: dict, state: dict, vm_name: str, term: str) -> bool:
    if term.lower() == "any":
        return True
    vm = _vm(state, vm_name)
    for g in nsx.get("groups", []):
        if g["name"] == term:
            return vm_name in g["members"]
    if term == vm_name:
        return True
    try:
        net = ipaddress.ip_network(term, strict=False)
        return ipaddress.ip_address(vm.get("ip", "")) in net
    except ValueError:
        return False


def _service_matches(rule_services: list[str], service: str) -> bool:
    return "ANY" in rule_services or service in rule_services or service == "ANY"


def evaluate(state: dict, src: str, dst: str, service: str) -> tuple[str, dict | None]:
    """First matching enabled rule decides; with the DFW disabled every flow passes."""
    nsx = state.get("nsx") or {}
    if not nsx.get("dfw_enabled", True):
        return "ALLOW", None
    for rule in nsx.get("firewall_rules", []):
        if not rule.get("enabled", True):
            continue
        if not (any(_vm_matches(nsx, state, src, t) for t in rule.get("sources", [])) and
                any(_vm_matches(nsx, state, dst, t) for t in rule.get("destinations", [])) and
                _service_matches(rule.get("services", []), service)):
            continue
        applied = rule.get("applied_to", "DFW")
        if applied != "DFW" and not (_vm_matches(nsx, state, src, applied) or _vm_matches(nsx, state, dst, applied)):
            continue
        return rule["action"], rule
    return "ALLOW", None


PROBE_VMS = ("web-prod-01", "api-prod-01", "db-prod-01", "monitor-prod-01")
PROBE_SERVICES = ("SSH", "HTTP", "HTTPS", "MySQL", "RDP")


def allowed_flows(state: dict) -> set[tuple[str, str, str]]:
    out = set()
    for s in PROBE_VMS:
        for d in PROBE_VMS:
            if s == d:
                continue
            for svc in PROBE_SERVICES:
                if evaluate(state, s, d, svc)[0] == "ALLOW":
                    out.add((s, d, svc))
    return out


def _new_rule_id(nsx: dict) -> str:
    nsx["seq"] = int(nsx.get("seq", 1)) + 1
    return f"rule-{nsx['seq']}"


def _split(value) -> list[str]:
    if isinstance(value, str):
        value = [v for v in re.split(r"[,\s]+", value) if v]
    if not isinstance(value, list) or not value or not all(isinstance(v, str) and v.strip() for v in value):
        raise ValueError("list required")
    return [v.strip() for v in value]


def _check_terms(nsx: dict, terms: list[str], what: str) -> str | None:
    names = {g["name"] for g in nsx.get("groups", [])}
    for t in terms:
        if t.lower() == "any" or t in names:
            continue
        try:
            ipaddress.ip_network(t, strict=False)
        except ValueError:
            return f"{what} '{t}' is not a security group, an IP address or a CIDR"
    return None


@vmware_ops.operation("nsx_rule_add", task="Add Distributed Firewall Rule")
def nsx_rule_add(state, p, ctx):
    nsx = state.get("nsx") or {}
    if not state.get("physics") or "groups" not in nsx:
        return None
    name = str(p.get("name") or "").strip()
    if not name or len(name) > 64:
        return {"ok": False, "error": "A rule needs a name of 1-64 characters"}
    if any(r["name"].lower() == name.lower() for r in nsx["firewall_rules"]):
        return {"ok": False, "error": f"A rule named '{name}' already exists"}
    try:
        sources, dests, services = _split(p.get("sources")), _split(p.get("destinations")), _split(p.get("services"))
    except ValueError:
        return {"ok": False, "error": "Sources, destinations and services are required"}
    for terms, what in ((sources, "Source"), (dests, "Destination")):
        err = _check_terms(nsx, terms, what)
        if err:
            return {"ok": False, "error": err}
    bad = [s for s in services if s not in SERVICES]
    if bad:
        return {"ok": False, "error": f"Unknown service {bad[0]}; choose from {', '.join(sorted(SERVICES))}"}
    action = str(p.get("action") or "ALLOW").upper()
    if action not in ACTIONS:
        return {"ok": False, "error": "Action must be ALLOW, DROP or REJECT"}
    applied = str(p.get("applied_to") or "DFW")
    if applied != "DFW" and _check_terms(nsx, [applied], "Applied-to"):
        return {"ok": False, "error": f"Applied-to '{applied}' is not a security group"}
    rules = nsx["firewall_rules"]
    try:
        pos = int(p.get("position", len(rules) - 1))
    except (TypeError, ValueError):
        return {"ok": False, "error": "Position must be a number"}
    if not 0 <= pos <= len(rules) - 1:
        return {"ok": False, "error": f"Position must be between 0 and {len(rules) - 1}: nothing can sit below the default rule"}
    rule = {"id": _new_rule_id(nsx), "name": name, "sources": sources, "destinations": dests, "services": services,
            "action": action, "applied_to": applied, "enabled": True}
    rules.insert(pos, rule)
    ctx.event(f"DFW rule '{name}' added at position {pos + 1}", "info", "NSX")
    return {"ok": True, "message": f"Rule '{name}' added at position {pos + 1}", "target": name}


def _rule(nsx: dict, rid) -> dict | None:
    return next((r for r in nsx.get("firewall_rules", []) if r["id"] == rid), None)


@vmware_ops.operation("nsx_rule_move", task="Reorder Distributed Firewall Rule")
def nsx_rule_move(state, p, ctx):
    nsx = state.get("nsx") or {}
    if not state.get("physics") or "groups" not in nsx:
        return None
    rule = _rule(nsx, p.get("rule_id"))
    if rule is None:
        return {"ok": False, "error": "Rule not found"}
    if rule.get("default"):
        return {"ok": False, "error": "The default rule always stays last"}
    rules = nsx["firewall_rules"]
    try:
        pos = int(p.get("position"))
    except (TypeError, ValueError):
        return {"ok": False, "error": "Position must be a number"}
    if not 0 <= pos <= len(rules) - 2:
        return {"ok": False, "error": f"Position must be between 0 and {len(rules) - 2}"}
    rules.remove(rule)
    rules.insert(pos, rule)
    ctx.event(f"DFW rule '{rule['name']}' moved to position {pos + 1}", "info", "NSX")
    return {"ok": True, "message": f"Rule '{rule['name']}' is now at position {pos + 1}", "target": rule["name"]}


@vmware_ops.operation("nsx_rule_edit", task="Edit Distributed Firewall Rule")
def nsx_rule_edit(state, p, ctx):
    nsx = state.get("nsx") or {}
    if not state.get("physics") or "groups" not in nsx:
        return None
    rule = _rule(nsx, p.get("rule_id"))
    if rule is None:
        return {"ok": False, "error": "Rule not found"}
    changed = []
    if "action" in p:
        action = str(p["action"]).upper()
        if action not in ACTIONS:
            return {"ok": False, "error": "Action must be ALLOW, DROP or REJECT"}
        rule["action"] = action
        changed.append("action")
    if "enabled" in p:
        if rule.get("default"):
            return {"ok": False, "error": "The default rule cannot be disabled"}
        rule["enabled"] = bool(p["enabled"])
        changed.append("enabled")
    if not changed:
        return {"ok": False, "error": "Nothing to change"}
    ctx.event(f"DFW rule '{rule['name']}' edited ({', '.join(changed)})", "info", "NSX")
    return {"ok": True, "message": f"Rule '{rule['name']}' updated", "target": rule["name"]}


@vmware_ops.operation("nsx_rule_delete", task="Delete Distributed Firewall Rule")
def nsx_rule_delete(state, p, ctx):
    nsx = state.get("nsx") or {}
    if not state.get("physics") or "groups" not in nsx:
        return None
    rule = _rule(nsx, p.get("rule_id"))
    if rule is None:
        return {"ok": False, "error": "Rule not found"}
    if rule.get("default"):
        return {"ok": False, "error": "The default rule cannot be deleted"}
    nsx["firewall_rules"].remove(rule)
    ctx.event(f"DFW rule '{rule['name']}' deleted", "warning", "NSX")
    return {"ok": True, "message": f"Rule '{rule['name']}' deleted", "target": rule["name"]}


@vmware_ops.operation("nsx_dfw_toggle", task="Toggle Distributed Firewall")
def nsx_dfw_toggle(state, p, ctx):
    nsx = state.get("nsx") or {}
    if not state.get("physics") or "groups" not in nsx:
        return None
    nsx["dfw_enabled"] = bool(p.get("enabled"))
    ctx.event(f"Distributed firewall {'enabled' if nsx['dfw_enabled'] else 'DISABLED'}", "warning" if not nsx["dfw_enabled"] else "info", "NSX")
    return {"ok": True, "message": f"Distributed firewall {'enabled' if nsx['dfw_enabled'] else 'disabled'}", "target": "DFW"}


@vmware_ops.operation("nsx_traceflow")
def nsx_traceflow(state, p, ctx):
    nsx = state.get("nsx") or {}
    if not state.get("physics") or "groups" not in nsx:
        return None
    src, dst, svc = p.get("source"), p.get("destination"), str(p.get("service") or "")
    if src not in PROBE_VMS or dst not in PROBE_VMS or src == dst:
        return {"ok": False, "error": "Choose two different VMs"}
    if svc not in SERVICES or svc == "ANY":
        return {"ok": False, "error": f"Choose a service: {', '.join(s for s in SERVICES if s != 'ANY')}"}
    verdict, rule = evaluate(state, src, dst, svc)
    result = {"source": src, "destination": dst, "service": svc, "verdict": verdict,
              "rule": rule["name"] if rule else "DFW disabled", "rule_id": rule["id"] if rule else None}
    nsx["last_trace"] = result
    return {"ok": True, "message": f"{src} -> {dst} {svc}: {verdict} by '{result['rule']}'", "trace": result}


# ── SRM ─────────────────────────────────────────────────────────────────────

# lab credential for the training DR vCenter, shown to the learner in the ticket (it protects nothing)
DR_VCENTER = {"address": "vcenter-dr.fixitlab.local", "user": "administrator@vsphere.local", "password": "lab123"}
TIER_ORDER = ("db-prod-01", "api-prod-01", "web-prod-01")  # start-up dependency: data first, then app, then web
RPO_TARGET_MIN = {"db-prod-01": 15, "api-prod-01": 60, "web-prod-01": 60}
RPO_CHOICES = (5, 15, 30, 60, 240, 1440)


def seed_srm(state: dict) -> None:
    state["srm"] = {
        "enabled": False, "site_a": "DC-Prod", "site_b": "DC-DR", "pairing": {"connected": False, "remote": None},
        "dr_datastore": {"name": "datastore-dr-01", "capacity_gb": 2000, "free_gb": 1500},
        "replications": {}, "protection_groups": [], "recovery_plans": [], "tests": [], "test_env": None,
        "replication_ok": False, "last_test": None, "failover_ready": False, "failover_executed": False,
        "rpo_targets": dict(RPO_TARGET_MIN), "rpo_choices": list(RPO_CHOICES),
    }


def _srm(state):
    srm = state.get("srm") or {}
    return srm if state.get("physics") and "pairing" in srm else None


@vmware_ops.operation("srm_pair_sites", task="Pair SRM Sites")
def srm_pair_sites(state, p, ctx):
    srm = _srm(state)
    if srm is None:
        return None
    addr, user, pw = str(p.get("address") or "").strip(), str(p.get("username") or "").strip(), str(p.get("password") or "")
    if not addr or not user or not pw:
        return {"ok": False, "error": "Address, user name and password are required"}
    if srm["pairing"]["connected"]:
        return {"ok": False, "error": f"Already paired with {srm['pairing']['remote']}"}
    if addr.lower() != DR_VCENTER["address"]:
        return {"ok": False, "error": f"Cannot connect to {addr}: the Platform Services Controller did not answer"}
    if user.lower() != DR_VCENTER["user"] or pw != DR_VCENTER["password"]:
        return {"ok": False, "error": "SSO login to the remote site failed: wrong user name or password"}
    srm["pairing"] = {"connected": True, "remote": addr}
    srm["enabled"] = True
    ctx.event(f"SRM paired DC-Prod with {addr}", "info", "SRM")
    return {"ok": True, "message": f"Sites paired: DC-Prod <-> DC-DR ({addr})", "target": "SRM"}


@vmware_ops.operation("srm_set_replication", task="Configure Replication")
def srm_set_replication(state, p, ctx):
    srm = _srm(state)
    if srm is None:
        return None
    if not srm["pairing"]["connected"]:
        return {"ok": False, "error": "Pair the sites before configuring replication"}
    name = p.get("vm_name")
    vm = _vm(state, name) if isinstance(name, str) else {}
    if not vm:
        return {"ok": False, "error": "VM not found"}
    try:
        rpo = int(p.get("rpo_minutes"))
    except (TypeError, ValueError):
        return {"ok": False, "error": "RPO must be a number of minutes"}
    if rpo not in RPO_CHOICES:
        return {"ok": False, "error": f"RPO must be one of {', '.join(map(str, RPO_CHOICES))} minutes"}
    ds = srm["dr_datastore"]
    existing = srm["replications"].get(name, {}).get("replica_gb", 0)
    need = int(vm.get("disk_gb") or 0)
    if ds["free_gb"] + existing < need:
        return {"ok": False, "error": f"{ds['name']} has {ds['free_gb']} GB free but the replica of {name} needs {need} GB"}
    ds["free_gb"] += existing - need
    srm["replications"][name] = {"rpo_min": rpo, "state": "ok", "replica_gb": need}
    ctx.event(f"Replication configured for {name} (RPO {rpo} min)", "info", "SRM")
    return {"ok": True, "message": f"{name} replicates every {rpo} minutes", "target": name}


@vmware_ops.operation("srm_create_protection_group", task="Create Protection Group")
def srm_create_pg(state, p, ctx):
    srm = _srm(state)
    if srm is None:
        return None
    name = str(p.get("name") or "").strip()
    vms = p.get("vms")
    if not name or len(name) > 64:
        return {"ok": False, "error": "A protection group needs a name of 1-64 characters"}
    if any(g["name"].lower() == name.lower() for g in srm["protection_groups"]):
        return {"ok": False, "error": f"A protection group named '{name}' already exists"}
    if not isinstance(vms, list) or not vms or not all(isinstance(v, str) for v in vms):
        return {"ok": False, "error": "Select at least one VM"}
    for v in vms:
        if v not in srm["replications"]:
            return {"ok": False, "error": f"{v} is not replicated — configure replication before protecting it"}
        if any(v in g["vms"] for g in srm["protection_groups"]):
            return {"ok": False, "error": f"{v} already belongs to a protection group"}
    srm["protection_groups"].append({"name": name, "vms": list(vms)})
    ctx.event(f"Protection group {name} created ({len(vms)} VMs)", "info", "SRM")
    return {"ok": True, "message": f"Protection group {name} created", "target": name}


@vmware_ops.operation("srm_create_recovery_plan", task="Create Recovery Plan")
def srm_create_plan(state, p, ctx):
    srm = _srm(state)
    if srm is None:
        return None
    name = str(p.get("name") or "").strip()
    groups = p.get("groups")
    if not name or len(name) > 64:
        return {"ok": False, "error": "A recovery plan needs a name of 1-64 characters"}
    if any(r["name"].lower() == name.lower() for r in srm["recovery_plans"]):
        return {"ok": False, "error": f"A recovery plan named '{name}' already exists"}
    if not isinstance(groups, list) or not groups:
        return {"ok": False, "error": "Select at least one protection group"}
    vms = []
    for g in groups:
        pg = next((x for x in srm["protection_groups"] if x["name"] == g), None)
        if pg is None:
            return {"ok": False, "error": f"Protection group '{g}' not found"}
        vms += pg["vms"]
    # a new plan starts every VM at the same priority level, in the order the groups list them
    srm["recovery_plans"].append({"name": name, "groups": list(groups), "priority": vms, "status": "ready"})
    ctx.event(f"Recovery plan {name} created", "info", "SRM")
    return {"ok": True, "message": f"Recovery plan {name} created", "target": name}


@vmware_ops.operation("srm_move_recovery_vm", task="Edit Recovery Plan")
def srm_move_vm(state, p, ctx):
    srm = _srm(state)
    if srm is None:
        return None
    plan = next((r for r in srm["recovery_plans"] if r["name"] == p.get("plan")), None)
    if plan is None:
        return {"ok": False, "error": "Recovery plan not found"}
    vm, direction = p.get("vm_name"), p.get("direction")
    if vm not in plan["priority"]:
        return {"ok": False, "error": f"{vm} is not part of {plan['name']}"}
    if direction not in ("up", "down"):
        return {"ok": False, "error": "Direction must be up or down"}
    i = plan["priority"].index(vm)
    j = i - 1 if direction == "up" else i + 1
    if not 0 <= j < len(plan["priority"]):
        return {"ok": False, "error": f"{vm} is already {'first' if direction == 'up' else 'last'}"}
    plan["priority"][i], plan["priority"][j] = plan["priority"][j], plan["priority"][i]
    return {"ok": True, "message": f"{vm} moved {direction} in {plan['name']}", "target": plan["name"]}


def plan_problems(state: dict, plan: dict) -> list[str]:
    srm = state["srm"]
    problems = []
    for vm in plan["priority"]:
        rep = srm["replications"].get(vm)
        if not rep or rep["state"] != "ok":
            problems.append(f"{vm} has no healthy replica")
        elif rep["rpo_min"] > srm["rpo_targets"].get(vm, 1440):
            problems.append(f"{vm} replicates every {rep['rpo_min']} min but its recovery objective is {srm['rpo_targets'][vm]} min")
    order = [v for v in plan["priority"] if v in TIER_ORDER]
    for i, a in enumerate(order):
        for b in order[i + 1:]:
            if TIER_ORDER.index(a) > TIER_ORDER.index(b):
                problems.append(f"{a} starts before {b}, which it depends on")
    missing = [v for v in TIER_ORDER if v not in plan["priority"]]
    if missing:
        problems.append(f"the plan does not recover {', '.join(missing)}")
    return problems


@vmware_ops.operation("srm_test_recovery_plan", task="Test Recovery Plan")
def srm_test_plan(state, p, ctx):
    srm = _srm(state)
    if srm is None:
        return None
    if not srm["pairing"]["connected"]:
        return {"ok": False, "error": "Pair the sites before testing a recovery plan"}
    plan = next((r for r in srm["recovery_plans"] if r["name"] == p.get("plan")), None)
    if plan is None:
        return {"ok": False, "error": "Recovery plan not found"}
    if srm.get("test_env"):
        return {"ok": False, "error": "A test is already running — clean it up first"}
    problems = plan_problems(state, plan)
    record = {"plan": plan["name"], "result": "failed" if problems else "passed", "problems": problems, "seq": len(srm["tests"]) + 1}
    srm["tests"].append(record)
    if problems:
        ctx.event(f"Test of {plan['name']} failed: {problems[0]}", "error", "SRM")
        return {"ok": True, "message": f"Test failed: {problems[0]}", "test": record, "target": plan["name"]}
    srm["test_env"] = {"plan": plan["name"], "vms": list(plan["priority"])}
    srm["cleaned_up"] = False
    srm["last_test"] = record["seq"]
    srm["failover_ready"] = True
    srm["replication_ok"] = True
    ctx.event(f"Test of {plan['name']} passed in an isolated network; production was not touched", "info", "SRM")
    return {"ok": True, "message": f"Test of {plan['name']} passed", "test": record, "target": plan["name"]}


@vmware_ops.operation("srm_cleanup_test", task="Clean Up Recovery Test")
def srm_cleanup(state, p, ctx):
    srm = _srm(state)
    if srm is None:
        return None
    if not srm.get("test_env"):
        return {"ok": False, "error": "There is no test environment to clean up"}
    srm["test_env"] = None
    srm["cleaned_up"] = True
    ctx.event("Recovery test environment removed", "info", "SRM")
    return {"ok": True, "message": "Test environment cleaned up", "target": "SRM"}


# ── legacy one-click actions must not touch a session built on these models ─────────────────────────────────────

def _legacy_nsx(state) -> bool:
    nsx = state.get("nsx") or {}
    return bool(state.get("physics") and "groups" in nsx)


@vmware_ops.operation("create_nsx_firewall_rule")
def legacy_nsx_rule(state, p, ctx):
    if not _legacy_nsx(state):
        return None
    return {"ok": False, "error": "Use Add rule in the distributed firewall: a rule needs security groups, services, an action and a position"}


@vmware_ops.operation("configure_srm")
def legacy_srm_configure(state, p, ctx):
    if _srm(state) is None:
        return None
    return {"ok": False, "error": "Sites are paired from the Site Recovery panel with the recovery vCenter's address and credentials"}


@vmware_ops.operation("srm_test_recovery")
def legacy_srm_test(state, p, ctx):
    if _srm(state) is None:
        return None
    return {"ok": False, "error": "Choose a recovery plan and use its Test button"}


@vmware_ops.operation("srm_failover")
def legacy_srm_failover(state, p, ctx):
    if _srm(state) is None:
        return None
    return {"ok": False, "error": "Planned migration is not available here: this environment only allows test recoveries"}
