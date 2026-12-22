"""Azure networking labs: NSG rule order, subnet + NIC NSGs, peering and user-defined routes.

Every task is derived from the NSG / route / peering model in `azure_ops`; none reads a flag the engine clears.
"""

from __future__ import annotations

from . import azure_labs as al
from . import azure_ops as ops

WORLD_NOTE = "vm-web01"
OFFICE = "203.0.113.0/24"
STRANGER = "198.51.100.7"          # an arbitrary Internet client


# ── azure-nsg-blocks-ssh: the allow rule is simply missing ───────────────────────────────────────────────────────
def _setup_missing_ssh(st: dict) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-web", [al.rule("AllowHTTP", 100, "Allow", "80")])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-web", "10.10.1.0/24", "nsg-web")])
    al.add_vm(st, "vm-web01", "10.10.1.4", vnet="vnet-prod", subnet="snet-web", pip=("pip-web01", "Static"))
    st["goal_note"] = "SSH to vm-web01 from the office (203.0.113.0/24) times out."


def _narrow_ssh_allowed(st: dict) -> tuple[bool, str]:
    vm = ops.vm_of(st, "vm-web01")
    flow = ops.ip_flow(st, vm, "Inbound", "TCP", ops.ADMIN_IP, 22)
    if flow["access"] != "Allow":
        return False, f"SSH from the office {ops.ADMIN_IP} is denied by rule {flow['rule']} in {flow['nsg']}"
    rule = next((r for r in ops.nsg_of(st, flow["nsg"])["rules"] if r["name"] == flow["rule"]), {})
    if rule.get("system") or str(rule.get("source", "*")).strip() in ("*", "Any", "Internet", "0.0.0.0/0"):
        return False, "SSH is allowed, but by a rule open to everyone: scope the source to the office range 203.0.113.0/24"
    return True, ""


def _ssh_closed_to_internet(st: dict) -> tuple[bool, str]:
    vm = ops.vm_of(st, "vm-web01")
    ok, _ = ops.vm_reachable_from(st, vm, STRANGER, 22)
    return al.ok(not ok, "SSH is reachable from an arbitrary Internet address: the allow rule is too broad")


def _web_still_open(st: dict) -> tuple[bool, str]:
    vm = ops.vm_of(st, "vm-web01")
    return al.ok(ops.vm_reachable_from(st, vm, STRANGER, 80)[0], "HTTP (80) to vm-web01 no longer works: the web rule must stay")


def _rdp_closed(st: dict) -> tuple[bool, str]:
    vm = ops.vm_of(st, "vm-web01")
    return al.ok(not ops.vm_reachable_from(st, vm, STRANGER, 3389)[0], "RDP (3389) was opened to the Internet")


al.LABS.register(
    "azure-nsg-blocks-ssh",
    title="Network Security Group Silently Blocking SSH to a Production VM",
    ticket="Engineers at the office (203.0.113.0/24) cannot SSH to vm-web01; the web site on port 80 works. Restore SSH for the office range only.",
    setup=_setup_missing_ssh,
    tasks=[
        ("diagnose", "Run IP flow verify for inbound TCP/22 to vm-web01 and read which rule decides it",
         "Network Watcher > IP flow verify: VM vm-web01, inbound TCP, remote 203.0.113.25, port 22 (or az network watcher test-ip-flow).",
         lambda st: al.ok(any(e.get("access") == "Deny" for e in ops.evidence(st, "ip_flow", vm="vm-web01", port=22)),
                          "Run IP flow verify on port 22 first so you can see which rule denies it")),
        ("allow-ssh", "Allow inbound SSH from the office range only (a narrowly scoped rule with a priority above 65000)",
         "Add an Inbound Allow TCP rule for port 22 whose source is 203.0.113.0/24, priority between 100 and 4096.", _narrow_ssh_allowed),
        ("verify", "Re-run IP flow verify and see Access: Allowed for the office address",
         "Run the same IP flow verify again after your change.",
         lambda st: (lambda a, b: al.ok(a[0] and bool(b), a[1] or "Run IP flow verify again and confirm it reports Allow"))(
             _narrow_ssh_allowed(st),
             [e for e in ops.evidence(st, "ip_flow", vm="vm-web01", port=22) if e.get("access") == "Allow"])),
    ],
    constraints=[_ssh_closed_to_internet, _web_still_open, _rdp_closed, al.not_deleted("vm-web01")],
    limitations=al.LIMITS,
)


# ── az-nsg-priority-ssh: an allow exists but a deny with a lower number shadows it ───────────────────────────────
def _setup_shadowed(st: dict) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-web", [
        al.rule("AllowHTTP", 100, "Allow", "80"),
        al.rule("Deny-SSH-Internet", 200, "Deny", "22", source="Internet"),
        al.rule("Allow-SSH-Office", 300, "Allow", "22", source=OFFICE),
    ])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-web", "10.10.1.0/24", "nsg-web")])
    al.add_vm(st, "vm-web01", "10.10.1.4", vnet="vnet-prod", subnet="snet-web", pip=("pip-web01", "Static"))


def _deny_rule_intact(st: dict) -> tuple[bool, str]:
    n = ops.nsg_of(st, "nsg-web")
    r = next((x for x in n["rules"] if x["name"] == "Deny-SSH-Internet"), None)
    return al.ok(bool(r) and r["access"] == "Deny" and r["destination_port"] == "22", "The security team's Deny-SSH-Internet rule was removed or changed: it must stay")


def _office_rule_scoped(st: dict) -> tuple[bool, str]:
    n = ops.nsg_of(st, "nsg-web")
    r = next((x for x in n["rules"] if x["name"] == "Allow-SSH-Office"), None)
    return al.ok(bool(r) and r["source"] == OFFICE and r["access"] == "Allow", "Allow-SSH-Office must stay an Allow limited to 203.0.113.0/24")


al.LABS.register(
    "az-nsg-priority-ssh",
    title="SSH Allowed in the NSG but Still Timing Out: Rule Priority",
    ticket="The office range has an Allow-SSH-Office rule on nsg-web, yet SSH to vm-web01 still times out. Security requires the Internet SSH deny to stay.",
    setup=_setup_shadowed,
    tasks=[
        ("diagnose", "Run IP flow verify for the office address on port 22 and identify the rule that denies it",
         "IP flow verify, inbound TCP, remote 203.0.113.25, port 22. The result names the deciding rule.",
         lambda st: al.ok(bool(ops.evidence(st, "ip_flow", vm="vm-web01", port=22, rule="Deny-SSH-Internet")),
                          "Run IP flow verify for 203.0.113.25 on port 22 and read the rule name it reports")),
        ("office-allowed", "Make the office address reach SSH on vm-web01",
         "Lower rules are processed first. Give the Allow rule a lower number than the Deny rule that matches the same traffic.", _narrow_ssh_allowed),
        ("deny-intact", "Keep the Internet deny in force and the office allow narrow: an unrelated Internet address must still be denied",
         "Do not delete or loosen anything; only the order should change.",
         lambda st: (lambda a, b, c: al.ok(a[0] and b[0] and c[0], a[1] or b[1] or c[1]))(_narrow_ssh_allowed(st), _deny_rule_intact(st), _ssh_closed_to_internet(st))),
        ("verify", "Re-run IP flow verify and see Access: Allowed for the office address",
         "Run the same check again after the change.",
         lambda st: al.ok(_narrow_ssh_allowed(st)[0] and any(e.get("access") == "Allow" for e in ops.evidence(st, "ip_flow", vm="vm-web01", port=22)),
                          "Confirm the fix with a fresh IP flow verify that reports Allow")),
    ],
    constraints=[_deny_rule_intact, _office_rule_scoped, _web_still_open, _rdp_closed, al.not_deleted("vm-web01")],
    limitations=al.LIMITS,
)


# ── az-nsg-subnet-nic-http: the subnet NSG allows web, the NIC NSG does not ──────────────────────────────────────
def _setup_nic_nsg(st: dict) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-snet-web", [al.rule("AllowWeb", 100, "Allow", "80,443", source="Internet")])
    al.add_nsg(st, "nsg-nic-web02", [al.rule("Allow-SSH-Mgmt", 100, "Allow", "22", source="10.10.5.0/24")])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-web", "10.10.1.0/24", "nsg-snet-web"), ("snet-mgmt", "10.10.5.0/24", "")])
    al.add_vm(st, "vm-web02", "10.10.1.5", vnet="vnet-prod", subnet="snet-web", nic_nsg="nsg-nic-web02", pip=("pip-web02", "Static"))
    al.add_vm(st, "vm-jump01", "10.10.5.10", vnet="vnet-prod", subnet="snet-mgmt")


def _port_open(port: int):
    def pred(st: dict) -> tuple[bool, str]:
        vm = ops.vm_of(st, "vm-web02")
        flow = ops.ip_flow(st, vm, "Inbound", "TCP", STRANGER, port)
        return al.ok(flow["access"] == "Allow", f"TCP/{port} from the Internet is denied by {flow['rule']} in {flow['nsg']} ({flow['layer']} NSG)")
    return pred


def _nic_nsg_kept(st: dict) -> tuple[bool, str]:
    vm = ops.vm_of(st, "vm-web02")
    return al.ok(vm.get("nic_nsg") == "nsg-nic-web02", "The per-NIC NSG was removed from vm-web02: security policy requires it to stay associated")


def _web02_ssh_policy(st: dict) -> tuple[bool, str]:
    vm = ops.vm_of(st, "vm-web02")
    if ops.vm_reachable_from(st, vm, STRANGER, 22)[0]:
        return False, "SSH to vm-web02 is open to the Internet"
    if not ops.vm_reachable_from(st, vm, "10.10.5.10", 22)[0]:
        return False, "SSH from the management subnet no longer works"
    return True, ""


def _subnet_rule_kept(st: dict) -> tuple[bool, str]:
    n = ops.nsg_of(st, "nsg-snet-web")
    return al.ok(any(r["name"] == "AllowWeb" for r in n["rules"]), "The subnet NSG rule AllowWeb was removed")


al.LABS.register(
    "az-nsg-subnet-nic-http",
    title="Web Site Unreachable: Subnet NSG Allows It but the NIC NSG Does Not",
    ticket="vm-web02's web site times out from the Internet although the subnet NSG allows 80 and 443. Security wants the per-NIC NSG kept.",
    setup=_setup_nic_nsg,
    tasks=[
        ("diagnose", "Run IP flow verify for inbound TCP/80 to vm-web02 and note which NSG layer denies it",
         "IP flow verify, vm-web02, inbound TCP, remote 198.51.100.7, port 80. Read the layer and rule in the result.",
         lambda st: al.ok(any(e.get("access") == "Deny" and e.get("layer") == "nic" for e in ops.evidence(st, "ip_flow", vm="vm-web02", port=80)),
                          "Run IP flow verify for port 80 on vm-web02 and read which layer denies it")),
        ("http", "Allow HTTP (80) from the Internet through BOTH NSGs",
         "Traffic must be allowed by the subnet NSG and the NIC NSG. Add the missing allow where it is missing.", _port_open(80)),
        ("https", "Allow HTTPS (443) from the Internet through both NSGs",
         "The same layer blocks 443. A comma list of ports in one rule is valid.", _port_open(443)),
        ("verify", "Re-run IP flow verify for 80 and 443 and see Allowed, with SSH still closed to the Internet",
         "Verify both ports again after the change.",
         lambda st: al.ok(_port_open(80)(st)[0] and _port_open(443)(st)[0] and _web02_ssh_policy(st)[0]
                          and any(e.get("access") == "Allow" for e in ops.evidence(st, "ip_flow", vm="vm-web02", port=80))
                          and any(e.get("access") == "Allow" for e in ops.evidence(st, "ip_flow", vm="vm-web02", port=443)),
                          "Run IP flow verify again for ports 80 and 443 after the fix; SSH must stay closed to the Internet")),
    ],
    constraints=[_nic_nsg_kept, _web02_ssh_policy, _subnet_rule_kept, al.not_deleted("vm-web02", "vm-jump01")],
    limitations=al.LIMITS,
)


# ── az-peering-udr-blackhole: one-way peering and a None route ───────────────────────────────────────────────────
def _setup_peering(st: dict) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-app", [])
    al.add_nsg(st, "nsg-shared", [al.rule("Allow-SQL-from-spoke", 100, "Allow", "1433", source="10.1.0.0/16")])
    al.add_vnet(st, "vnet-spoke", "10.1.0.0/16", [("snet-app", "10.1.1.0/24", "nsg-app")])
    al.add_vnet(st, "vnet-hub", "10.0.0.0/16", [("snet-shared", "10.0.1.0/24", "nsg-shared")])
    st["route_tables"] = [{"name": "rt-spoke", "resource_group": al.RG, "routes": [
        {"name": "default-via-nva", "prefix": "0.0.0.0/0", "next_hop_type": "VirtualAppliance", "next_hop_ip": "10.0.250.4"},
        {"name": "hub-blackhole", "prefix": "10.0.0.0/16", "next_hop_type": "None", "next_hop_ip": ""}]}]
    ops.subnet_of(st, "vnet-spoke", "snet-app")["route_table"] = "rt-spoke"
    st["vnets"][0]["peerings"] = [{"name": "peer-spoke-to-hub", "remote_vnet": "vnet-hub", "state": "Initiated", "allow_vnet_access": True, "allow_forwarded_traffic": False}]
    al.add_vm(st, "vm-app01", "10.1.1.4", vnet="vnet-spoke", subnet="snet-app")
    al.add_vm(st, "vm-db01", "10.0.1.4", vnet="vnet-hub", subnet="snet-shared")
    al.refresh(st)


def _peerings_connected(st: dict) -> tuple[bool, str]:
    for v, want in (("vnet-spoke", "vnet-hub"), ("vnet-hub", "vnet-spoke")):
        p = next((q for q in (ops.vnet_of(st, v) or {}).get("peerings") or [] if q["remote_vnet"] == want), None)
        if not p:
            return False, f"{v} has no peering to {want}: a peering is Connected only when both VNets have one"
        if p["state"] != "Connected":
            return False, f"the peering {p['name']} on {v} is {p['state']}"
    return True, ""


def _no_blackhole(st: dict) -> tuple[bool, str]:
    hop = ops.next_hop(st, "vnet-spoke", "snet-app", "10.0.1.4")
    return al.ok(bool(hop) and hop["next_hop_type"] == "VNetPeering",
                 f"traffic from snet-app to 10.0.1.4 still leaves via {hop['next_hop_type'] if hop else 'no route'}"
                 f"{' (route ' + hop['name'] + ')' if hop and hop['name'] else ''} instead of the peering")


def _db_reachable(st: dict) -> tuple[bool, str]:
    r = ops.connection_test(st, "vm-app01", "vm-db01", 1433)
    return al.ok(r["reachable"], f"vm-app01 cannot reach vm-db01:1433: {r['reason']}")


def _forced_tunnel_kept(st: dict) -> tuple[bool, str]:
    rt = ops.route_table_of(st, "rt-spoke")
    sn = ops.subnet_of(st, "vnet-spoke", "snet-app")
    kept = bool(rt) and any(r["name"] == "default-via-nva" and r["prefix"] == "0.0.0.0/0" and r["next_hop_type"] == "VirtualAppliance" for r in rt["routes"])
    return al.ok(kept and sn.get("route_table") == "rt-spoke", "The default route through the firewall appliance (forced tunnelling) was removed or the route table detached")


def _db_nsg_narrow(st: dict) -> tuple[bool, str]:
    n = ops.nsg_of(st, "nsg-shared")
    r = next((x for x in n["rules"] if x["name"] == "Allow-SQL-from-spoke"), None)
    bad = [x["name"] for x in n["rules"] if x["access"] == "Allow" and x["direction"] == "Inbound" and not x.get("system")
           and str(x.get("source")) in ("*", "Internet", "Any") and ops.port_match(x.get("destination_port"), 1433)]
    return al.ok(bool(r) and r["source"] == "10.1.0.0/16" and not bad, "The database NSG was loosened: SQL must stay limited to the spoke range")


al.LABS.register(
    "az-peering-udr-blackhole",
    title="Spoke VM Cannot Reach the Hub Database: Peering and Route Table",
    ticket="vm-app01 (vnet-spoke) cannot connect to SQL on vm-db01 (vnet-hub). The network team peered the VNets and added a route table during an incident. Keep the forced-tunnel default route.",
    setup=_setup_peering,
    tasks=[
        ("diagnose", "Run a connection test from vm-app01 to vm-db01 on port 1433 and read where it fails",
         "Network Watcher > Connection troubleshoot (az network watcher test-connectivity), source vm-app01, destination vm-db01, port 1433.",
         lambda st: al.ok(any(e.get("reachable") is False for e in ops.evidence(st, "connectivity", src="vm-app01", port=1433)),
                          "Run a connection test from vm-app01 to vm-db01 on 1433 and read the failing step")),
        ("peering", "Make the VNet peering Connected in both directions",
         "A peering stays Initiated until the other VNet has a peering back. Create the missing one on the hub.", _peerings_connected),
        ("route", "Remove the user-defined route that drops hub traffic so the next hop to 10.0.1.4 is the peering",
         "Check the next hop (az network watcher show-next-hop) and the effective routes of vm-app01's NIC. A user route beats a system route of the same prefix.",
         lambda st: al.ok(_no_blackhole(st)[0] and _peerings_connected(st)[0], _no_blackhole(st)[1] or _peerings_connected(st)[1])),
        ("verify", "Run the connection test again and see vm-db01:1433 Reachable",
         "Repeat the connection test from vm-app01 after both fixes.",
         lambda st: al.ok(_db_reachable(st)[0] and any(e.get("reachable") is True for e in ops.evidence(st, "connectivity", src="vm-app01", port=1433)),
                          _db_reachable(st)[1] or "Run the connection test again to confirm it is reachable")),
    ],
    constraints=[_forced_tunnel_kept, _db_nsg_narrow, al.not_deleted("vm-app01", "vm-db01"),
                 lambda st: al.ok(ops.vnet_of(st, "vnet-hub")["address_space"] == "10.0.0.0/16" and ops.vnet_of(st, "vnet-spoke")["address_space"] == "10.1.0.0/16",
                                  "A VNet address space was changed")],
    limitations=al.LIMITS,
)
