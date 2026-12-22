"""More graded Azure labs: NSG hygiene (outbound, typos, east-west, LB probe, unassociated NSG), storage lockdown, Key Vault access
policies, RBAC scope and offboarding, alert noise, VM right-sizing and orphaned disks.

Same contract as the other families: every task is a predicate over engine state, never a flag the engine clears.
"""

from __future__ import annotations

from . import azure_labs as al
from . import azure_ops as ops

OFFICE = "203.0.113.0/24"
OFFICE_IP = "203.0.113.25"
STRANGER = "198.51.100.7"


def _both(*results: tuple[bool, str]) -> tuple[bool, str]:
    for ok, why in results:
        if not ok:
            return False, why
    return True, ""


def _flow(st: dict, vm: str, direction: str, ip: str, port: int) -> dict:
    return ops.ip_flow(st, ops.vm_of(st, vm), direction, "TCP", ip, port)


def _flow_is(vm: str, direction: str, ip: str, port: int, access: str, why: str):
    def pred(st: dict) -> tuple[bool, str]:
        f = _flow(st, vm, direction, ip, port)
        return al.ok(f["access"] == access, why.format(rule=f["rule"], nsg=f["nsg"]))
    return pred


def _saw_flow(vm: str, port: int, access: str, direction: str, why: str, **extra):
    def pred(st: dict) -> tuple[bool, str]:
        return al.ok(any(e.get("access") == access and e.get("direction", "Inbound") == direction
                         for e in ops.evidence(st, "ip_flow", vm=vm, port=port, **extra)), why)
    return pred


def _rule_present(nsg: str, name: str, why: str, **fields):
    def pred(st: dict) -> tuple[bool, str]:
        n = ops.nsg_of(st, nsg)
        r = next((x for x in (n or {}).get("rules", []) if x["name"] == name), None)
        return al.ok(bool(r) and all(str(r.get(k)) == str(v) for k, v in fields.items()), why)
    return pred


# ═══ az-nsg-outbound-deny ═══════════════════════════════════════════════════════════════════════════════════════
GATEWAY = "192.0.2.10"          # the payment gateway (TEST-NET-1, public)
EXFIL = "198.51.100.9"          # any other Internet host


def _setup_outbound(st: dict) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-app", [al.rule("Allow-HTTPS-In-LB", 100, "Allow", "443", source="AzureLoadBalancer"),
                               al.rule("Deny-Internet-Out", 200, "Deny", "*", direction="Outbound", destination="Internet")])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-app", "10.10.2.0/24", "nsg-app")])
    al.add_vm(st, "vm-pay01", "10.10.2.4", vnet="vnet-prod", subnet="snet-app")


al.LABS.register(
    "az-nsg-outbound-deny",
    title="Payment Service Cannot Call Its Gateway: Outbound NSG Deny",
    ticket="After a security hardening change, vm-pay01 times out calling the payment gateway at 192.0.2.10 on 443. Security wants outbound Internet "
           "blocked EXCEPT for that gateway range (192.0.2.0/24); the blanket deny rule must stay.",
    setup=_setup_outbound,
    tasks=[
        ("diagnose", "Run IP flow verify for OUTBOUND TCP/443 from vm-pay01 to 192.0.2.10 and read the denying rule",
         "Network Watcher > IP flow verify: direction Outbound, remote IP 192.0.2.10, port 443. The result names the rule.",
         _saw_flow("vm-pay01", 443, "Deny", "Outbound", "Run an OUTBOUND IP flow verify to 192.0.2.10 on 443 and read the rule that denies it")),
        ("allow-gateway", "Allow outbound 443 to the gateway range 192.0.2.0/24 with a priority below the blanket deny",
         "Add an Outbound Allow rule: destination 192.0.2.0/24, port 443, priority lower than 200 (the deny).",
         _flow_is("vm-pay01", "Outbound", GATEWAY, 443, "Allow", "Outbound 443 to the gateway is denied by rule {rule} in {nsg}")),
        ("others-blocked", "Keep every other Internet destination blocked (a different host on 443 must still be denied)",
         "Scope the allow to the gateway CIDR, not Internet or *.",
         lambda st: _both(_flow_is("vm-pay01", "Outbound", GATEWAY, 443, "Allow", "The gateway is still blocked")(st),
                          _flow_is("vm-pay01", "Outbound", EXFIL, 443, "Deny", "Another Internet host is now reachable on 443: the allow is too broad")(st))),
        ("verify", "Re-run the outbound IP flow verify to 192.0.2.10 and see Access: Allowed",
         "Repeat the Outbound check after your change.",
         lambda st: al.ok(_flow(st, "vm-pay01", "Outbound", GATEWAY, 443)["access"] == "Allow" and _flow(st, "vm-pay01", "Outbound", EXFIL, 443)["access"] == "Deny"
                          and _saw_flow("vm-pay01", 443, "Allow", "Outbound", "")(st)[0],
                          "Run the outbound IP flow verify again and confirm it reports Allow for 192.0.2.10")),
    ],
    constraints=[_rule_present("nsg-app", "Deny-Internet-Out", "The Deny-Internet-Out rule was deleted or changed: it must stay", access="Deny", direction="Outbound", priority=200),
                 _flow_is("vm-pay01", "Outbound", EXFIL, 80, "Deny", "Outbound HTTP to the Internet was opened"),
                 _flow_is("vm-pay01", "Inbound", STRANGER, 22, "Deny", "SSH from the Internet became reachable"),
                 al.not_deleted("vm-pay01")],
    limitations=al.LIMITS + ["Only NSG outbound rules are modelled: there is no Azure Firewall, NAT gateway, service-tag catalog for PaaS (Storage, Sql) or private endpoint, so the gateway is a plain CIDR."],
)


# ═══ az-nsg-port-typo ═══════════════════════════════════════════════════════════════════════════════════════════
def _setup_typo(st: dict) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-api", [al.rule("Allow-API-Office", 100, "Allow", "8433", source="203.0.133.0/24")])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-api", "10.10.4.0/24", "nsg-api")])
    al.add_vm(st, "vm-api01", "10.10.4.4", vnet="vnet-prod", subnet="snet-api", pip=("pip-api01", "Static"))


def _api_ok(st: dict) -> tuple[bool, str]:
    return _flow_is("vm-api01", "Inbound", OFFICE_IP, 8443, "Allow", "The office (203.0.113.25) is denied on 8443 by rule {rule}")(st)


def _api_scoped(st: dict) -> tuple[bool, str]:
    return _both(_flow_is("vm-api01", "Inbound", STRANGER, 8443, "Deny", "8443 is open to the whole Internet: only the office range may reach the API")(st),
                 _flow_is("vm-api01", "Inbound", OFFICE_IP, 22, "Deny", "SSH is open to the office: only port 8443 was requested")(st))


al.LABS.register(
    "az-nsg-port-typo",
    title="API Port Closed by a Typo in the NSG Rule",
    ticket="The office (203.0.113.0/24) cannot reach the new API on vm-api01, which listens on TCP 8443. Allow-API-Office exists on nsg-api and was reviewed, "
           "yet connections time out. Fix it without opening the API to the Internet.",
    setup=_setup_typo,
    tasks=[
        ("diagnose", "Run IP flow verify from the office address 203.0.113.25 to vm-api01 port 8443",
         "IP flow verify, inbound TCP, remote 203.0.113.25, local port 8443. Note that the rule you expected does not match.",
         _saw_flow("vm-api01", 8443, "Deny", "Inbound", "Run IP flow verify from 203.0.113.25 to port 8443 first")),
        ("fix", "Correct the rule so the office address is allowed on 8443",
         "Open Allow-API-Office and compare its source range and port with the ticket: both were mistyped.", _api_ok),
        ("scope", "Make sure only the office can reach 8443 (an Internet address is still denied) and SSH stays closed",
         "Edit the existing rule instead of adding a wide one.", lambda st: _both(_api_ok(st), _api_scoped(st))),
        ("verify", "Re-run IP flow verify for 8443 and see Access: Allowed",
         "Repeat the check from 203.0.113.25.",
         lambda st: al.ok(_api_ok(st)[0] and _api_scoped(st)[0] and _saw_flow("vm-api01", 8443, "Allow", "Inbound", "")(st)[0],
                          "Confirm with a fresh IP flow verify that reports Allow from the office")),
    ],
    constraints=[_flow_is("vm-api01", "Inbound", STRANGER, 3389, "Deny", "RDP is open to the Internet"), al.not_deleted("vm-api01")],
    limitations=al.LIMITS,
)


# ═══ az-nsg-east-west-segmentation ══════════════════════════════════════════════════════════════════════════════
def _setup_eastwest(st: dict) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-web", [al.rule("Allow-HTTPS", 100, "Allow", "443", source="Internet")])
    al.add_nsg(st, "nsg-app", [])
    al.add_nsg(st, "nsg-data", [al.rule("Deny-VNet-In", 300, "Deny", "*", source="VirtualNetwork")])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-web", "10.10.1.0/24", "nsg-web"), ("snet-app", "10.10.2.0/24", "nsg-app"),
                                                  ("snet-data", "10.10.3.0/24", "nsg-data")])
    al.add_vm(st, "vm-web01", "10.10.1.4", vnet="vnet-prod", subnet="snet-web")
    al.add_vm(st, "vm-app01", "10.10.2.4", vnet="vnet-prod", subnet="snet-app")
    al.add_vm(st, "vm-db01", "10.10.3.4", vnet="vnet-prod", subnet="snet-data")


def _db_from(src: str):
    def pred(st: dict) -> tuple[bool, str]:
        r = ops.connection_test(st, src, "vm-db01", 5432)
        return r["reachable"], r["reason"]
    return pred


def _web_blocked(st: dict) -> tuple[bool, str]:
    ok, _ = _db_from("vm-web01")(st)
    return al.ok(not ok, "vm-web01 can reach the database on 5432: the web tier must stay segmented from the data tier")


al.LABS.register(
    "az-nsg-east-west-segmentation",
    title="App Tier Cannot Reach PostgreSQL: East-West Deny in the Data Subnet",
    ticket="vm-app01 (snet-app, 10.10.2.0/24) cannot connect to PostgreSQL on vm-db01 (snet-data, 10.10.3.0/24) port 5432. Security put a blanket Deny-VNet-In on nsg-data; "
           "the web tier (snet-web) must stay blocked from the database.",
    setup=_setup_eastwest,
    tasks=[
        ("diagnose", "Run a connection test from vm-app01 to vm-db01 on 5432 and read the failing step",
         "Network Watcher > Connection troubleshoot: source vm-app01, destination vm-db01, port 5432.",
         lambda st: al.ok(any(e.get("reachable") is False for e in ops.evidence(st, "connectivity", src="vm-app01", port=5432)),
                          "Run the connection test from vm-app01 on 5432 and read where it fails")),
        ("allow-app", "Allow TCP/5432 from the app subnet 10.10.2.0/24 into the data subnet, ahead of the deny",
         "Add an Inbound Allow rule on nsg-data: source 10.10.2.0/24, port 5432, priority lower than 300.", _db_from("vm-app01")),
        ("segment", "Prove the web tier is still blocked from the database",
         "The allow must name the app subnet, not VirtualNetwork or *. Test vm-web01 -> vm-db01:5432.",
         lambda st: _both(_db_from("vm-app01")(st), _web_blocked(st))),
        ("verify", "Run the connection test from vm-app01 again and see Reachable",
         "Repeat the connection test from vm-app01 after the change.",
         lambda st: al.ok(_db_from("vm-app01")(st)[0] and _web_blocked(st)[0]
                          and any(e.get("reachable") is True for e in ops.evidence(st, "connectivity", src="vm-app01", port=5432)),
                          "Run the connection test from vm-app01 again to confirm it is reachable")),
    ],
    constraints=[_rule_present("nsg-data", "Deny-VNet-In", "The Deny-VNet-In rule was removed or changed: the data subnet must stay default-deny", access="Deny", priority=300),
                 _flow_is("vm-db01", "Inbound", STRANGER, 5432, "Deny", "The database is reachable from the Internet"),
                 al.not_deleted("vm-web01", "vm-app01", "vm-db01")],
    limitations=al.LIMITS,
)


# ═══ az-nsg-lb-probe-blocked ════════════════════════════════════════════════════════════════════════════════════
def _setup_probe(st: dict) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-web", [al.rule("Allow-HTTP-Internet", 100, "Allow", "80", source="Internet"),
                               al.rule("Deny-All-Inbound-Custom", 4000, "Deny", "*")])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-web", "10.10.1.0/24", "nsg-web")])
    al.add_vm(st, "vm-web01", "10.10.1.4", vnet="vnet-prod", subnet="snet-web")
    al.add_vm(st, "vm-web02", "10.10.1.5", vnet="vnet-prod", subnet="snet-web")


def _probe_allowed(st: dict) -> tuple[bool, str]:
    f = _flow(st, "vm-web01", "Inbound", ops.LB_PROBE_IP, 80)
    if f["access"] != "Allow":
        return False, f"The load balancer health probe (168.63.129.16 -> 80) is denied by {f['rule']} in {f['nsg']}"
    n = ops.nsg_of(st, "nsg-web")
    r = next((x for x in n["rules"] if x["name"] == f["rule"]), {})
    if r.get("system") or str(r.get("source")) in ("*", "Any", "0.0.0.0/0"):
        return False, "The probe is allowed, but only by a rule open to everyone: use the AzureLoadBalancer service tag as the source"
    return True, ""


al.LABS.register(
    "az-nsg-lb-probe-blocked",
    title="Load Balancer Marks Every Web VM Unhealthy: Probe Blocked by a Custom Deny",
    ticket="The public load balancer reports vm-web01 and vm-web02 as down although nginx is running and port 80 works from the Internet for direct tests. "
           "Someone added Deny-All-Inbound-Custom at priority 4000 on nsg-web. Do not remove it.",
    setup=_setup_probe,
    tasks=[
        ("diagnose", "Run IP flow verify with the probe source 168.63.129.16 to port 80 on vm-web01 and read the denying rule",
         "IP flow verify, inbound TCP, remote 168.63.129.16 (the platform address behind the AzureLoadBalancer tag), port 80.",
         _saw_flow("vm-web01", 80, "Deny", "Inbound", "Run IP flow verify from 168.63.129.16 on port 80 and read the rule", remote=ops.LB_PROBE_IP)),
        ("allow-probe", "Allow the AzureLoadBalancer source to reach port 80, with a priority below 4000",
         "Add an Inbound Allow rule: source tag AzureLoadBalancer, port 80, priority below 4000. The default allow at 65001 is shadowed by the custom deny.", _probe_allowed),
        ("still-closed", "Keep the custom deny in place: SSH from the Internet is still denied while HTTP from the Internet still works",
         "Do not widen the new rule to * and do not delete Deny-All-Inbound-Custom.",
         lambda st: _both(_probe_allowed(st), _flow_is("vm-web01", "Inbound", STRANGER, 22, "Deny", "SSH from the Internet is reachable")(st),
                          _flow_is("vm-web01", "Inbound", STRANGER, 80, "Allow", "HTTP from the Internet no longer works")(st))),
        ("verify", "Re-run IP flow verify from 168.63.129.16 and see Access: Allowed",
         "Repeat the probe-source check after the change.",
         lambda st: al.ok(_probe_allowed(st)[0] and _saw_flow("vm-web01", 80, "Allow", "Inbound", "", remote=ops.LB_PROBE_IP)(st)[0],
                          "Run IP flow verify from 168.63.129.16 again to confirm it reports Allow")),
    ],
    constraints=[_rule_present("nsg-web", "Deny-All-Inbound-Custom", "Deny-All-Inbound-Custom was removed or changed: it must stay", access="Deny", priority=4000),
                 _flow_is("vm-web02", "Inbound", STRANGER, 22, "Deny", "SSH from the Internet reached vm-web02"), al.not_deleted("vm-web01", "vm-web02")],
    limitations=al.LIMITS + ["There is no load balancer resource in this lab: the probe is modelled as traffic from 168.63.129.16, the address the AzureLoadBalancer tag stands for."],
)


# ═══ az-subnet-nsg-not-associated ═══════════════════════════════════════════════════════════════════════════════
def _setup_unassoc(st: dict) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-app", [])
    al.add_nsg(st, "nsg-data", [al.rule("Allow-PG-From-App", 100, "Allow", "5432", source="10.10.2.0/24")])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-app", "10.10.2.0/24", "nsg-app"), ("snet-data", "10.10.3.0/24", "")])
    al.add_vm(st, "vm-app01", "10.10.2.4", vnet="vnet-prod", subnet="snet-app")
    al.add_vm(st, "vm-db01", "10.10.3.4", vnet="vnet-prod", subnet="snet-data", pip=("pip-db01", "Static"))


def _db_closed(st: dict) -> tuple[bool, str]:
    f = _flow(st, "vm-db01", "Inbound", STRANGER, 5432)
    return al.ok(f["access"] == "Deny", f"PostgreSQL (5432) on vm-db01 is reachable from the Internet ({f['rule']})")


def _db_app_ok(st: dict) -> tuple[bool, str]:
    r = ops.connection_test(st, "vm-app01", "vm-db01", 5432)
    return al.ok(r["reachable"], f"The app tier can no longer reach the database: {r['reason']}")


al.LABS.register(
    "az-subnet-nsg-not-associated",
    title="Database Exposed to the Internet: the Prepared NSG Was Never Associated",
    ticket="A scan shows PostgreSQL on vm-db01 (public IP, subnet snet-data) answering from the Internet. The hardened nsg-data was created last sprint (Allow 5432 from the app "
           "subnet only) but the subnet still shows no NSG. Close the exposure without breaking the app tier.",
    setup=_setup_unassoc,
    tasks=[
        ("diagnose", "Run IP flow verify from an Internet address to vm-db01 port 5432 and see that nothing filters it",
         "IP flow verify, inbound TCP, remote 198.51.100.7, port 5432. The result reports no network security group.",
         lambda st: al.ok(any(e.get("access") == "Allow" and e.get("layer") == "none" for e in ops.evidence(st, "ip_flow", vm="vm-db01", port=5432)),
                          "Run IP flow verify from 198.51.100.7 to vm-db01 on 5432 and read that no NSG applies")),
        ("associate", "Associate nsg-data with the subnet snet-data",
         "Virtual networks > snet-data > Network security group (az network vnet subnet update --network-security-group nsg-data).",
         lambda st: al.ok(ops.subnet_of(st, "vnet-prod", "snet-data").get("nsg") == "nsg-data", "snet-data has no NSG association")),
        ("closed", "Confirm the Internet is now denied on 5432",
         "Run IP flow verify again.", lambda st: _both(al.ok(ops.subnet_of(st, "vnet-prod", "snet-data").get("nsg") == "nsg-data", "Associate nsg-data first"), _db_closed(st))),
        ("verify", "Confirm the app tier still reaches the database with a connection test",
         "Network Watcher > Connection troubleshoot vm-app01 -> vm-db01 on 5432, and a fresh IP flow verify from the Internet showing Deny.",
         lambda st: al.ok(_db_closed(st)[0] and _db_app_ok(st)[0]
                          and any(e.get("reachable") is True for e in ops.evidence(st, "connectivity", src="vm-app01", port=5432))
                          and any(e.get("access") == "Deny" for e in ops.evidence(st, "ip_flow", vm="vm-db01", port=5432)),
                          _db_closed(st)[1] if not _db_closed(st)[0] else (_db_app_ok(st)[1] if not _db_app_ok(st)[0] else
                                                                          "Run a connection test from vm-app01 and an IP flow verify from the Internet after the fix"))),
    ],
    constraints=[_rule_present("nsg-data", "Allow-PG-From-App", "The Allow-PG-From-App rule was removed or changed", source="10.10.2.0/24", access="Allow"),
                 lambda st: al.ok(not any(r["access"] == "Allow" and not r.get("system") and str(r.get("source")) in ("*", "Internet", "Any") and r["direction"] == "Inbound"
                                          for r in ops.nsg_of(st, "nsg-data")["rules"]), "nsg-data was loosened with an Internet allow rule"),
                 al.not_deleted("vm-app01", "vm-db01")],
    limitations=al.LIMITS + ["The model allows traffic when no NSG applies at all (as with a Basic-SKU public IP); a Standard-SKU public IP is closed by default in real Azure."],
)


# ═══ az-storage-lockdown ════════════════════════════════════════════════════════════════════════════════════════
LEAK = "stfixitlableak"


def _setup_lockdown(st: dict) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-app", [])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-app", "10.10.2.0/24", "nsg-app")])
    al.add_vm(st, "vm-app01", "10.10.2.4", vnet="vnet-prod", subnet="snet-app", identity="mi-app01")
    sa = al.add_storage(st, LEAK, default_action="Allow", containers=["exports", "app-data"])
    sa["allow_blob_public_access"] = True
    sa["blob_containers"][0]["public_access"] = "Blob"
    sa["ip_rules"] = ["198.51.100.0/24"]            # an old vendor range nobody removed
    al.assign(st, "mi-app01", "Storage Blob Data Reader", ops.rid(al.RG, "Microsoft.Storage", "storageAccounts", LEAK))


def _app_reads(st: dict) -> tuple[bool, str]:
    r = ops.storage_access(st, LEAK, source={"vm": "vm-app01"}, auth={"kind": "entra", "principal": "mi-app01"}, op="read")
    return al.ok(r["ok"], f"The app (vm-app01 as mi-app01) can no longer read the account: {r.get('detail') or r['message']}")


def _net_closed(st: dict) -> tuple[bool, str]:
    sa = ops.sa_of(st, LEAK)
    if sa["network_default_action"] != "Deny":
        return False, "The firewall default action is still Allow: any client on the Internet can reach the account"
    ok, why = ops.storage_network_allows(st, sa, {"ip": STRANGER})
    return al.ok(not ok, f"A client on 198.51.100.7 can still reach the account ({why}): remove the stale vendor IP range")


al.LABS.register(
    "az-storage-lockdown",
    title="Leaked Export Container: Lock Down a Storage Account Without Breaking the App",
    ticket="The exports container of stfixitlableak was found readable anonymously. Disable anonymous access, close the firewall to the Internet (including an old vendor "
           "IP range nobody removed) and keep the application on vm-app01 (identity mi-app01) working.",
    setup=_setup_lockdown,
    tasks=[
        ("public", "Disable anonymous blob access on the storage account",
         "Storage account > Configuration > Allow blob anonymous access: off (az storage account update --allow-blob-public-access false).",
         lambda st: al.ok(ops.sa_of(st, LEAK)["allow_blob_public_access"] is False, "Anonymous blob access is still allowed on the account")),
        ("firewall", "Set the firewall default action to Deny and remove the stale vendor IP range so the Internet is blocked",
         "Networking > Selected networks. The IP rule 198.51.100.0/24 would still let the old vendor range in.", _net_closed),
        ("app", "Keep vm-app01 working: service endpoint on snet-app plus a virtual network rule",
         "With Deny in force the app's traffic is only allowed from a listed subnet that has the Microsoft.Storage endpoint.",
         lambda st: _both(_net_closed(st), _app_reads(st))),
        ("verify", "Test read access from vm-app01 as mi-app01 (must succeed) and from Cloud Shell, which is outside the allowed networks (must fail)",
         "Storage account > Test access, once from vm-app01 and once from Cloud Shell, with Microsoft Entra.",
         lambda st: al.ok(_net_closed(st)[0] and _app_reads(st)[0]
                          and any(e.get("source") == "vm-app01" and e.get("ok") is True for e in ops.evidence(st, "storage_probe", account=LEAK))
                          and any(e.get("source") == ops.CLOUD_SHELL_IP and e.get("code") == "AuthorizationFailure" for e in ops.evidence(st, "storage_probe", account=LEAK)),
                          "Run the access test from vm-app01 (succeeds) and from Cloud Shell (denied) after the lockdown")),
    ],
    constraints=[lambda st: al.ok(len(ops.sa_of(st, LEAK)["blob_containers"]) == 2, "A container was deleted: only the access settings may change"),
                 lambda st: al.ok(not any(r["principal"] == "mi-app01" and r["role"] in ops.PRIVILEGED_ROLES for r in st["role_assignments"]), "mi-app01 was given a privileged role"),
                 lambda st: al.ok(ops.sa_of(st, LEAK).get("public_network_access") != "Disabled", "Public network access was disabled outright: the app needs the service endpoint path"),
                 al.not_deleted("vm-app01")],
    limitations=al.LIMITS + ["Container-level access levels are not editable: the account-level anonymous setting overrides them. Only service endpoints and IP rules are modelled (no private endpoints)."],
)


# ═══ az-keyvault-access-policy-offboarding ══════════════════════════════════════════════════════════════════════
KV = "kv-billing-prod"
LEAVER = "j.doe@fixitlab.onmicrosoft.com"


def _setup_kvpol(st: dict) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-app", [])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-app", "10.10.2.0/24", "nsg-app")])
    al.add_vm(st, "vm-billing01", "10.10.2.4", vnet="vnet-prod", subnet="snet-app", identity="mi-billing")
    kv = al.add_keyvault(st, KV, rbac=False, secrets=["billing-db-password", "stripe-webhook-secret"])
    kv["access_policies"] = [{"principal": "mi-billing", "secret_permissions": ["list"]},
                             {"principal": LEAVER, "secret_permissions": ["get", "list", "set", "delete", "purge"]},
                             {"principal": "ci-pipeline", "secret_permissions": ["get", "list", "set"]}]


def _pol(st: dict, principal: str) -> list[str] | None:
    p = next((x for x in ops.kv_of(st, KV)["access_policies"] if x["principal"] == principal), None)
    return None if p is None else list(p["secret_permissions"])


def _billing_ok(st: dict) -> tuple[bool, str]:
    perms = _pol(st, "mi-billing")
    if perms is None or "get" not in perms:
        return False, "mi-billing has no 'get' secret permission in the vault access policy (it can only list names)"
    extra = set(perms) - {"get", "list"}
    return al.ok(not extra, f"mi-billing was given more than it needs ({', '.join(sorted(extra))}): read-only means get and list")


al.LABS.register(
    "az-keyvault-access-policy-offboarding",
    title="Key Vault Access Policy: Missing 'get' for the App and a Departed Admin Still Listed",
    ticket="The billing app (managed identity mi-billing) lists secret names from kv-billing-prod but gets 403 reading billing-db-password. The vault uses the access-policy "
           "model. While you are there: j.doe left the company last month but still has full secret permissions including purge.",
    setup=_setup_kvpol,
    tasks=[
        ("diagnose", "Test reading a secret as mi-billing and read the 403 message",
         "Key vault > Test access: principal mi-billing, get secret. The message says which permission is missing.",
         lambda st: al.ok(any(e.get("principal") == "mi-billing" and e.get("ok") is False and e.get("op") == "getSecret" for e in ops.evidence(st, "kv_probe", vault=KV)),
                          "Test a secret read (get) as mi-billing first")),
        ("grant", "Give mi-billing read-only secret permissions: get and list, nothing else",
         "Set the access policy for mi-billing with secret permissions get,list (az keyvault set-policy --secret-permissions get list).", _billing_ok),
        ("offboard", "Remove the departed admin j.doe@fixitlab.onmicrosoft.com from the vault's access policies",
         "az keyvault delete-policy --object-id j.doe@fixitlab.onmicrosoft.com, or remove the policy in the portal.",
         lambda st: al.ok(_pol(st, LEAVER) is None, "j.doe still has an access policy on the vault")),
        ("verify", "Test the secret read as mi-billing again and see it succeed",
         "Repeat the secret read as mi-billing after your changes.",
         lambda st: al.ok(_billing_ok(st)[0] and _pol(st, LEAVER) is None and ops.kv_access(st, KV, "mi-billing", "getSecret")["ok"]
                          and any(e.get("principal") == "mi-billing" and e.get("ok") is True for e in ops.evidence(st, "kv_probe", vault=KV)),
                          _billing_ok(st)[1] if not _billing_ok(st)[0] else "Test a secret read as mi-billing again, and make sure the leaver's policy is gone")),
    ],
    constraints=[lambda st: al.ok(_pol(st, "ci-pipeline") == ["get", "list", "set"], "The ci-pipeline access policy was changed or removed: it is not part of this ticket"),
                 lambda st: al.ok(ops.kv_of(st, KV)["rbac_authorization"] is False, "The vault permission model was switched: only the access policies should change"),
                 lambda st: al.ok(ops.kv_of(st, KV)["purge_protection"] and len(ops.kv_of(st, KV)["secrets"]) == 2, "A secret was removed or purge protection was disabled")],
    limitations=al.LIMITS + ["Only secret permissions are modelled (no keys or certificates), and access policies are principal-name based rather than Entra object IDs."],
)


# ═══ az-rbac-vm-contributor-scope ═══════════════════════════════════════════════════════════════════════════════
BOB = "bob@fixitlab.onmicrosoft.com"
RESTART = "Microsoft.Compute/virtualMachines/restart/action"


def _setup_vmcontrib(st: dict) -> None:
    al.reset_world(st)
    st["resource_groups"] = [{"name": "rg-web", "location": al.REGION, "resources": 0}, {"name": "rg-data", "location": al.REGION, "resources": 0}]
    al.add_nsg(st, "nsg-app", [])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-app", "10.10.2.0/24", "nsg-app")])
    for name, ip, rg in (("vm-web01", "10.10.2.4", "rg-web"), ("vm-db01", "10.10.2.5", "rg-data")):
        vm = al.add_vm(st, name, ip, vnet="vnet-prod", subnet="snet-app")
        vm["resource_group"] = rg
    al.assign(st, BOB, "Reader", ops.rid_sub())


def _can(st: dict, vm: str) -> bool:
    return ops.rbac_check(st, BOB, RESTART, ops.vm_scope(st, ops.vm_of(st, vm)))[0]


def _scoped_right(st: dict) -> tuple[bool, str]:
    if not _can(st, "vm-web01"):
        return False, "bob still cannot restart vm-web01 (Reader only reads)"
    if _can(st, "vm-db01"):
        return False, "bob can also restart vm-db01 in rg-data: the role is scoped too widely (subscription instead of the web resource group)"
    return True, ""


al.LABS.register(
    "az-rbac-vm-contributor-scope",
    title="On-call Engineer Needs to Restart Web VMs, Not Everything: Role and Scope",
    ticket="bob@fixitlab.onmicrosoft.com is on call for the web tier and gets AuthorizationFailed when he restarts vm-web01 (rg-web). He must NOT be able to touch vm-db01 (rg-data) "
           "or delete anything. Grant the least privilege that does the job.",
    setup=_setup_vmcontrib,
    tasks=[
        ("diagnose", "Use Check access to confirm bob cannot restart vm-web01",
         "Access control (IAM) > Check access: principal bob@fixitlab.onmicrosoft.com, action Microsoft.Compute/virtualMachines/restart/action, scope the VM.",
         lambda st: al.ok(any(e.get("principal") == BOB and e.get("allowed") is False and "vm-web01" in str(e.get("scope")) for e in ops.evidence(st, "check_access")),
                          "Run Check access for bob on vm-web01 first")),
        ("grant", "Grant bob a VM role at the rg-web scope (or on vm-web01) that allows the restart",
         "Virtual Machine Contributor is the built-in role for managing VMs; scope it to resource group rg-web.", _scoped_right),
        ("least-privilege", "Make sure bob has no Owner/Contributor role and nothing above the resource group beyond his existing Reader",
         "Only a VM-management role at rg-web or the VM itself.",
         lambda st: al.ok(_scoped_right(st)[0] and not any(r["principal"] == BOB and (r["role"] in ops.PRIVILEGED_ROLES) for r in st["role_assignments"]),
                          _scoped_right(st)[1] or "bob holds a privileged role (Owner/Contributor/...): remove it")),
        ("verify", "Run Check access again: restart is allowed on vm-web01 and denied on vm-db01",
         "Check access for both VMs.",
         lambda st: al.ok(_scoped_right(st)[0]
                          and any(e.get("principal") == BOB and e.get("allowed") is True and "vm-web01" in str(e.get("scope")) for e in ops.evidence(st, "check_access"))
                          and any(e.get("principal") == BOB and e.get("allowed") is False and "vm-db01" in str(e.get("scope")) for e in ops.evidence(st, "check_access")),
                          _scoped_right(st)[1] or "Run Check access for vm-web01 (allowed) and vm-db01 (denied) after the grant")),
    ],
    constraints=[lambda st: al.ok(not ops.rbac_check(st, BOB, "Microsoft.Compute/virtualMachines/delete", ops.vm_scope(st, ops.vm_of(st, "vm-db01")))[0], "bob can delete vm-db01"),
                 lambda st: al.ok(not ops.rbac_check(st, BOB, "Microsoft.Authorization/roleAssignments/write", ops.rid_sub())[0], "bob can write role assignments"),
                 al.not_deleted("vm-web01", "vm-db01")],
    limitations=al.LIMITS + ["Only the built-in roles listed in the role picker exist; deny assignments, PIM and custom roles are not modelled."],
)


# ═══ az-rbac-leaver-cleanup ═════════════════════════════════════════════════════════════════════════════════════
CONTRACTOR = "contractor.lee@fixitlab.onmicrosoft.com"


def _setup_leaver(st: dict) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-app", [])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-app", "10.10.2.0/24", "nsg-app")])
    al.add_vm(st, "vm-app01", "10.10.2.4", vnet="vnet-prod", subnet="snet-app")
    al.add_storage(st, "stfixitlableave", containers=["reports"])
    al.add_keyvault(st, "kv-leave-prod", rbac=True, secrets=["api-key"])
    al.assign(st, CONTRACTOR, "Contributor", ops.rid_sub())
    al.assign(st, CONTRACTOR, "Storage Blob Data Contributor", ops.rid(al.RG, "Microsoft.Storage", "storageAccounts", "stfixitlableave"))
    al.assign(st, CONTRACTOR, "Key Vault Secrets Officer", ops.rid(al.RG, "Microsoft.KeyVault", "vaults", "kv-leave-prod"))
    al.assign(st, "grp-platform", "Contributor", ops.rid_rg(al.RG))
    al.assign(st, "sp-deploy", "Website Contributor", ops.rid_rg(al.RG))


def _leaver_assignments(st: dict) -> list[dict]:
    return [r for r in st["role_assignments"] if r["principal"] == CONTRACTOR]


def _can_delete(st: dict, who: str) -> bool:
    return ops.rbac_check(st, who, "Microsoft.Compute/virtualMachines/delete", ops.vm_scope(st, ops.vm_of(st, "vm-app01")))[0]


al.LABS.register(
    "az-rbac-leaver-cleanup",
    title="Contractor Offboarding: Remove Every Role Assignment Without Locking Out the Team",
    ticket="contractor.lee@fixitlab.onmicrosoft.com finished today. Remove all of their access: they hold roles at the subscription, a storage account and a key vault. "
           "The platform team group (grp-platform) and the deployment service principal (sp-deploy) must keep working.",
    setup=_setup_leaver,
    tasks=[
        ("diagnose", "Use Check access to confirm the contractor can still delete vm-app01",
         "Access control (IAM) > Check access: contractor.lee@..., action Microsoft.Compute/virtualMachines/delete, scope vm-app01.",
         lambda st: al.ok(any(e.get("principal") == CONTRACTOR and e.get("allowed") is True for e in ops.evidence(st, "check_access")),
                          "Run Check access for the contractor first and see that access is still granted")),
        ("remove", "Remove all three role assignments of the contractor (subscription, storage account, key vault)",
         "Access control (IAM) > Role assignments: filter by the contractor and remove each row (az role assignment delete --ids ...).",
         lambda st: al.ok(not _leaver_assignments(st), f"The contractor still holds {len(_leaver_assignments(st))} role assignment(s): "
                          + ", ".join(f"{r['role']}" for r in _leaver_assignments(st)))),
        ("team-kept", "Check that grp-platform and sp-deploy keep their access",
         "Do not remove assignments of other principals.",
         lambda st: al.ok(_can_delete(st, "grp-platform") and any(r["principal"] == "sp-deploy" for r in st["role_assignments"]),
                          "The platform team lost access or the deployment service principal's role was removed")),
        ("verify", "Run Check access for the contractor again and see it denied, then for grp-platform and see it allowed",
         "Check access for both principals.",
         lambda st: al.ok(not _leaver_assignments(st) and not _can_delete(st, CONTRACTOR) and _can_delete(st, "grp-platform")
                          and any(e.get("principal") == CONTRACTOR and e.get("allowed") is False for e in ops.evidence(st, "check_access"))
                          and any(e.get("principal") == "grp-platform" and e.get("allowed") is True for e in ops.evidence(st, "check_access")),
                          "Run Check access for the contractor (denied) and for grp-platform (allowed) after the cleanup")),
    ],
    constraints=[lambda st: al.ok(any(r["principal"] == "grp-platform" and r["role"] == "Contributor" for r in st["role_assignments"])
                                  and any(r["principal"] == "sp-deploy" and r["role"] == "Website Contributor" for r in st["role_assignments"]), "grp-platform or sp-deploy lost its role assignment"),
                 lambda st: al.ok(any(r["principal"] == ops.ADMIN_PRINCIPAL and r["role"] == "Owner" for r in st["role_assignments"]), "The administrator's Owner assignment was removed"),
                 al.not_deleted("vm-app01")],
    limitations=al.LIMITS + ["Group membership, PIM eligible assignments and Entra sign-in revocation are not modelled: the lab covers Azure RBAC role assignments only."],
)


# ═══ az-monitor-alert-storm ═════════════════════════════════════════════════════════════════════════════════════
def _setup_storm(st: dict) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-web", [])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-web", "10.10.1.0/24", "nsg-web")])
    for i, cpu in enumerate((1.8, 0.4, 0.5, 0.7), start=1):
        al.add_vm(st, f"vm-web0{i}", f"10.10.1.{3 + i}", vnet="vnet-prod", subnet="snet-web", workload={"cpu_demand_vcpus": cpu})
    st["monitor"] = {
        "action_groups": [{"name": "ag-oncall", "short_name": "oncall", "receivers": [{"name": "sre", "type": "email", "address": "oncall-sre@fixitlab.example", "enabled": True}]},
                          {"name": "ag-all-hands", "short_name": "allhands", "receivers": [{"name": "everyone", "type": "email", "address": "all-engineering@fixitlab.example", "enabled": True}]}],
        "alert_rules": [{"name": "alert-cpu-any", "scopes": [ops.vm_scope(st, ops.vm_of(st, f"vm-web0{i}")) for i in range(1, 5)], "metric": "Percentage CPU",
                         "operator": "GreaterThan", "threshold": 5.0, "window": "PT5M", "frequency": "PT1M", "severity": 2, "enabled": True,
                         "action_groups": ["ag-oncall", "ag-all-hands"]}]}


def _storm_rule(st: dict) -> dict:
    return st["monitor"]["alert_rules"][0]


def _storm_row(st: dict) -> dict:
    return next(a for a in ops.alert_states(st) if a["name"] == "alert-cpu-any")


def _storm_quiet(st: dict) -> tuple[bool, str]:
    row = _storm_row(st)
    healthy = [v for v in row["fired_on"] if v != "vm-web01"]
    if healthy:
        return False, f"The rule still fires on healthy VMs ({', '.join(healthy)}): raise the threshold above their load"
    return al.ok("vm-web01" in row["fired_on"], "The rule no longer fires on vm-web01, which really is at 90% CPU: the threshold is now too high")


def _storm_routing(st: dict) -> tuple[bool, str]:
    row = _storm_row(st)
    mails = [n for n in row["notified"]]
    if any("all-engineering" in n for n in mails):
        return False, "The whole engineering list is still emailed on every firing: detach ag-all-hands from this rule"
    return al.ok("email:oncall-sre@fixitlab.example" in mails, "The on-call engineer would not be notified: ag-oncall must stay attached")


al.LABS.register(
    "az-monitor-alert-storm",
    title="Alert Storm: CPU Rule Fires on Every VM and Pages the Whole Company",
    ticket="alert-cpu-any (CPU greater than 5) fires constantly on four web VMs and mails all-engineering@ every minute. Only vm-web01 (about 90% CPU) is a real problem. "
           "Cut the noise: keep monitoring all four VMs and keep the on-call engineer paged.",
    setup=_setup_storm,
    tasks=[
        ("threshold", "Raise the threshold so only the VM that is really hot fires (between 60 and 89)",
         "Healthy VMs run at 20 to 35 percent; vm-web01 at 90. Edit the condition's threshold.", _storm_quiet),
        ("routing", "Detach the all-hands action group from the rule, keeping ag-oncall",
         "Edit the rule's action groups (az monitor metrics alert update --remove-actions ag-all-hands).", _storm_routing),
        ("coverage", "Keep all four VMs in the rule's scope (no coverage was lost by quieting it)",
         "Do not remove scopes to make the noise stop.",
         lambda st: al.ok(len(_storm_rule(st)["scopes"]) == 4 and _storm_rule(st)["enabled"], "A VM was removed from the scope or the rule was disabled: silencing is not fixing")),
        ("verify", "Confirm the rule is Fired on vm-web01 only and notifies only the on-call address",
         "Open Monitor and read the rule's state line.",
         lambda st: al.ok(_storm_quiet(st)[0] and _storm_routing(st)[0] and len(_storm_rule(st)["scopes"]) == 4 and _storm_rule(st)["enabled"],
                          _storm_quiet(st)[1] or _storm_routing(st)[1] or "Keep all four VMs in scope and the rule enabled")),
    ],
    constraints=[lambda st: al.ok(_storm_rule(st)["metric"] == "Percentage CPU" and len(st["monitor"]["alert_rules"]) == 1, "The rule's metric changed or it was replaced"),
                 lambda st: al.ok(len(ops.vm_of(st, "vm-web01") and st["vms"]) == 4, "A VM was deleted")],
    limitations=al.LIMITS + ["Alerts evaluate immediately from a fixed CPU figure; evaluation windows, alert processing rules and notification throttling are not simulated."],
)


# ═══ az-cost-rightsize-idle-vms ═════════════════════════════════════════════════════════════════════════════════
BUDGET = 250.0


def _setup_cost(st: dict) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-app", [])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-app", "10.10.2.0/24", "nsg-app")])
    for name, size, cpu, mem in (("vm-batch01", "Standard_D8s_v5", 0.5, 3.0), ("vm-batch02", "Standard_D4s_v5", 0.4, 2.5),
                                 ("vm-api01", "Standard_D4s_v5", 2.6, 9.0), ("vm-dev01", "Standard_B2s", 0.1, 1.0)):
        al.add_vm(st, name, f"10.10.2.{4 + len(st['vms'])}", vnet="vnet-prod", subnet="snet-app", size=size,
                  workload={"cpu_demand_vcpus": cpu, "mem_demand_gb": mem})


def _compute_total(st: dict) -> float:
    return round(sum(i["monthly"] for i in ops.billing(st)["items"] if i["type"] == "Virtual machine compute"), 2)


def _healthy_load(st: dict) -> tuple[bool, str]:
    for vm in st["vms"]:
        if vm["power_state"] != "running":
            continue
        cpu, mem = ops.vm_metric(st, vm, "Percentage CPU"), ops.vm_metric(st, vm, "Memory Used %")
        if (cpu is not None and cpu > 80) or (mem is not None and mem > 85):
            return False, f"{vm['name']} would run at {cpu}% CPU and {mem}% memory: the new size is too small for its workload"
    return True, ""


def _right(vm: str):
    def pred(st: dict) -> tuple[bool, str]:
        v = ops.vm_of(st, vm)
        return al.ok(v["size"] in ("Standard_B2s", "Standard_B2ms", "Standard_D2s_v5") and v["power_state"] == "running",
                     f"{vm} is {v['size']}: it uses under 0.5 vCPU and 3 GB, so a 2 vCPU size is plenty (and it must stay running)")
    return pred


al.LABS.register(
    "az-cost-rightsize-idle-vms",
    title="Cloud Bill Review: Right-Size Idle VMs Without Hurting the Busy One",
    ticket="Finance wants the monthly VM compute cost under $250 (it is about $590). vm-batch01 and vm-batch02 are almost idle, vm-dev01 is a dev box nobody uses outside office hours, "
           "and vm-api01 is a busy production API that must not change.",
    setup=_setup_cost,
    tasks=[
        ("batch01", "Resize vm-batch01 to a 2 vCPU size that still fits its workload",
         "Virtual machines > Size. Compare CPU and memory use before choosing (B2s, B2ms or D2s_v5).", _right("vm-batch01")),
        ("batch02", "Resize vm-batch02 to a 2 vCPU size that still fits its workload",
         "Same approach: its demand is about 0.4 vCPU and 2.5 GB.", _right("vm-batch02")),
        ("dev", "Deallocate vm-dev01 (Stop deallocate) so it stops costing compute",
         "An OS shutdown keeps billing; use Stop (deallocate).", lambda st: al.ok(ops.vm_of(st, "vm-dev01")["power_state"] == "deallocated", "vm-dev01 is not deallocated (an OS shutdown still bills compute)")),
        ("verify", "Reach a monthly compute total under $250 while no VM is overloaded and vm-api01 is unchanged",
         "Open Cost analysis to read the new total.",
         lambda st: al.ok(_right("vm-batch01")(st)[0] and _right("vm-batch02")(st)[0] and ops.vm_of(st, "vm-dev01")["power_state"] == "deallocated"
                          and _compute_total(st) < BUDGET and _healthy_load(st)[0],
                          f"Compute is ${_compute_total(st)} per month (target under ${BUDGET:.0f}) or a VM is overloaded")),
    ],
    constraints=[lambda st: al.ok(ops.vm_of(st, "vm-api01")["size"] == "Standard_D4s_v5" and ops.vm_of(st, "vm-api01")["power_state"] == "running", "vm-api01 (production) was resized or stopped"),
                 _healthy_load, al.not_deleted("vm-batch01", "vm-batch02", "vm-api01", "vm-dev01")],
    limitations=al.LIMITS + ["Prices are illustrative training numbers, not Azure rates; reservations, savings plans, spot pricing and burstable credit behaviour are not modelled."],
)


# ═══ az-disk-orphan-cleanup ═════════════════════════════════════════════════════════════════════════════════════
def _setup_orphans(st: dict) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-app", [])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-app", "10.10.2.0/24", "nsg-app")])
    vm = al.add_vm(st, "vm-app01", "10.10.2.4", vnet="vnet-prod", subnet="snet-app")
    al.add_disk(st, "app01-data", 256, "Premium_SSD_LRS", attached_to="vm-app01", tags={"env": "prod"})
    vm["data_disks"] = ["app01-data"]
    vm["data_disk_luns"] = {"app01-data": {"lun": 0, "caching": "None"}}
    al.add_disk(st, "old-build-cache", 512, "Premium_SSD_LRS", tags={"env": "ci"})
    al.add_disk(st, "vm-web03_OsDisk", 128, "Premium_SSD_LRS", os_disk=True, tags={"env": "retired"})
    al.add_disk(st, "report-export-disk", 256, "Premium_SSD_LRS")
    hold = al.add_disk(st, "db-restore-2025", 1024, "Premium_SSD_LRS", tags={"retain": "legal-hold"})
    hold["lock"] = "CanNotDelete"
    st["snapshots"] = []


def _disk_cost(st: dict) -> float:
    return round(sum(i["monthly"] for i in ops.billing(st)["items"] if i["type"] == "Managed disk"), 2)


def _snap_of(st: dict, disk: str) -> bool:
    return any(s.get("source_disk") == disk for s in st.get("snapshots") or [])


al.LABS.register(
    "az-disk-orphan-cleanup",
    title="Orphaned Disks: Clean Up the Bill Without Losing Data You Cannot Recreate",
    ticket="Four unattached managed disks are costing about $253 a month. old-build-cache (CI scratch) and vm-web03_OsDisk (a retired VM) can go. report-export-disk is untagged and "
           "nobody remembers what is on it: keep a snapshot before deleting it. db-restore-2025 is under a legal hold lock and must stay.",
    setup=_setup_orphans,
    tasks=[
        ("scratch", "Delete the disposable orphans old-build-cache and vm-web03_OsDisk",
         "Disks > Delete (az disk delete). Both are unattached, tagged env=ci / env=retired.",
         lambda st: al.ok(not ops.disk_of(st, "old-build-cache") and not ops.disk_of(st, "vm-web03_OsDisk"), "old-build-cache and vm-web03_OsDisk are still there")),
        ("snapshot", "Snapshot report-export-disk before touching it",
         "Disks > Snapshots: create one from report-export-disk (az snapshot create --source report-export-disk).",
         lambda st: al.ok(_snap_of(st, "report-export-disk"), "There is no snapshot of report-export-disk: take one before deleting")),
        ("export", "Delete report-export-disk now that its data is safe in the snapshot",
         "Only after the snapshot exists.", lambda st: al.ok(_snap_of(st, "report-export-disk") and not ops.disk_of(st, "report-export-disk"),
                                                           "report-export-disk still exists, or it was deleted without a snapshot")),
        ("verify", "Disk cost drops under $250 a month with the legal-hold disk and the attached data disk untouched",
         "Open Cost analysis; db-restore-2025 is protected by a delete lock.",
         lambda st: al.ok(_disk_cost(st) < 250 and ops.disk_of(st, "db-restore-2025") and ops.disk_of(st, "app01-data") and _snap_of(st, "report-export-disk")
                          and not ops.disk_of(st, "report-export-disk"), f"Disk cost is ${_disk_cost(st)} a month; delete the three orphans (snapshot first) and keep the rest")),
    ],
    constraints=[lambda st: al.ok(bool(ops.disk_of(st, "db-restore-2025")), "db-restore-2025 (legal hold) was deleted"),
                 lambda st: al.ok(bool(ops.disk_of(st, "app01-data")) and ops.disk_of(st, "app01-data")["state"] == "Attached", "The attached data disk app01-data was detached or deleted"),
                 lambda st: al.ok(bool(ops.disk_of(st, "vm-app01_OsDisk")), "vm-app01's OS disk was deleted"), al.not_deleted("vm-app01")],
    limitations=al.LIMITS + ["Resource locks are modelled as a flag on the disk that refuses deletion; Azure Policy, backup vaults and soft-delete of disks are not modelled."],
)


# ═══ az-udr-default-route-blackhole ═════════════════════════════════════════════════════════════════════════════
PKG_REPO = "52.239.1.10"


def _setup_udr_none(st: dict) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-app", [])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-app", "10.10.2.0/24", "nsg-app")])
    al.add_vm(st, "vm-app01", "10.10.2.4", vnet="vnet-prod", subnet="snet-app")
    st["route_tables"] = [{"name": "rt-app", "resource_group": al.RG, "routes": [
        {"name": "default-drop", "prefix": "0.0.0.0/0", "next_hop_type": "None", "next_hop_ip": ""},
        {"name": "to-onprem", "prefix": "10.20.0.0/16", "next_hop_type": "VirtualNetworkGateway", "next_hop_ip": ""}]}]
    ops.subnet_of(st, "vnet-prod", "snet-app")["route_table"] = "rt-app"


def _egress_ok(st: dict) -> tuple[bool, str]:
    hop = ops.next_hop(st, "vnet-prod", "snet-app", PKG_REPO)
    if not hop or hop["next_hop_type"] != "Internet":
        return False, f"Traffic to {PKG_REPO} still leaves via {hop['next_hop_type'] if hop else 'no route'}" + (f" (route {hop['name']})" if hop and hop["name"] else "")
    return True, ""


def _onprem_kept(st: dict) -> tuple[bool, str]:
    rt = ops.route_table_of(st, "rt-app")
    sn = ops.subnet_of(st, "vnet-prod", "snet-app")
    kept = bool(rt) and any(r["name"] == "to-onprem" and r["prefix"] == "10.20.0.0/16" and r["next_hop_type"] == "VirtualNetworkGateway" for r in rt["routes"])
    return al.ok(kept and sn.get("route_table") == "rt-app", "The on-premises route 10.20.0.0/16 was removed or the route table was detached from snet-app")


al.LABS.register(
    "az-udr-default-route-blackhole",
    title="No Outbound Internet After a Network Change: Default Route to None",
    ticket="vm-app01 cannot reach the package repository 52.239.1.10 on 443 since the network team attached route table rt-app to snet-app. The NSG allows outbound. "
           "The on-premises route 10.20.0.0/16 through the gateway must keep working.",
    setup=_setup_udr_none,
    tasks=[
        ("diagnose", "Query the next hop from vm-app01 to 52.239.1.10 and read which route captures it",
         "Network Watcher > Next hop: VM vm-app01, destination 52.239.1.10 (az network watcher show-next-hop).",
         lambda st: al.ok(any(e.get("hop") == "None" for e in ops.evidence(st, "next_hop", vm="vm-app01", dest=PKG_REPO)),
                          "Run Next hop for 52.239.1.10 on vm-app01 and read the route that drops it")),
        ("fix", "Make the next hop for 52.239.1.10 the Internet",
         "A user route beats the system 0.0.0.0/0 route. Delete default-drop, or replace it with a route whose next hop type is Internet.", _egress_ok),
        ("onprem", "Keep the on-premises route and the route table association in place",
         "Only the drop route is faulty.", lambda st: _both(_egress_ok(st), _onprem_kept(st))),
        ("verify", "Run the connection test to 52.239.1.10 on 443 and see Reachable",
         "Network Watcher > Connection troubleshoot: source vm-app01, destination 52.239.1.10, port 443.",
         lambda st: al.ok(_egress_ok(st)[0] and _onprem_kept(st)[0] and ops.connection_test(st, "vm-app01", PKG_REPO, 443)["reachable"]
                          and any(e.get("reachable") is True for e in ops.evidence(st, "connectivity", src="vm-app01", dest=PKG_REPO)),
                          _egress_ok(st)[1] or "Run the connection test again after the fix")),
    ],
    constraints=[_onprem_kept, al.not_deleted("vm-app01")],
    limitations=al.LIMITS + ["Only the next-hop type is modelled for user routes; there is no real NVA, BGP route propagation or forced-tunnelling to an on-premises network."],
)


# ═══ az-monitor-memory-alert-inverted ═══════════════════════════════════════════════════════════════════════════
def _setup_memalert(st: dict) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-web", [])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-web", "10.10.1.0/24", "nsg-web")])
    for i, mem in ((1, 3.2), (2, 7.6), (3, 3.0)):
        al.add_vm(st, f"vm-web0{i}", f"10.10.1.{3 + i}", vnet="vnet-prod", subnet="snet-web", size="Standard_B2ms", workload={"mem_demand_gb": mem})
    st["monitor"] = {
        "action_groups": [{"name": "ag-oncall", "short_name": "oncall", "receivers": [{"name": "sre", "type": "email", "address": "oncall-sre@fixitlab.example", "enabled": True}]}],
        "alert_rules": [{"name": "alert-mem-high", "scopes": [ops.vm_scope(st, ops.vm_of(st, f"vm-web0{i}")) for i in (1, 2, 3)], "metric": "Memory Used %",
                         "operator": "LessThan", "threshold": 50.0, "window": "PT5M", "frequency": "PT1M", "severity": 2, "enabled": True, "action_groups": ["ag-oncall"]}]}


def _mem_row(st: dict) -> dict:
    return next(a for a in ops.alert_states(st) if a["name"] == "alert-mem-high")


def _mem_right(st: dict) -> tuple[bool, str]:
    r = st["monitor"]["alert_rules"][0]
    row = _mem_row(st)
    if r["operator"] not in ("GreaterThan", "GreaterThanOrEqual"):
        return False, f"The condition is memory {r['operator']} {r['threshold']}: it fires on the healthy VMs and stays quiet on the one that is leaking"
    if set(row["fired_on"]) != {"vm-web02"}:
        return False, f"alert-mem-high fires on {', '.join(row['fired_on']) or 'nothing'}: it must fire on vm-web02 (95% memory) and not on the others (about 40%)"
    return al.ok("email:oncall-sre@fixitlab.example" in row["notified"], "The on-call engineer would not be notified")


al.LABS.register(
    "az-monitor-memory-alert-inverted",
    title="Memory Alert Pages for Healthy VMs and Misses the Leak: Inverted Condition",
    ticket="alert-mem-high pages on-call for vm-web01 and vm-web03 (about 40 percent memory) all night, while vm-web02 (a memory leak at about 95 percent) never triggers it. "
           "Fix the rule so it fires for the leaking VM only.",
    setup=_setup_memalert,
    tasks=[
        ("operator", "Correct the condition so high memory is what fires (greater than)",
         "The rule says Memory Used % less than 50, the opposite of what a leak alert needs.",
         lambda st: al.ok(st["monitor"]["alert_rules"][0]["operator"] in ("GreaterThan", "GreaterThanOrEqual"), "The operator still says less than: the alert fires when memory is LOW")),
        ("threshold", "Use a threshold between 70 and 94 so only the leaking VM crosses it",
         "Healthy VMs sit near 40 percent; vm-web02 is at 95 percent.",
         lambda st: al.ok(70 <= float(st["monitor"]["alert_rules"][0]["threshold"]) <= 94, f"Threshold is {st['monitor']['alert_rules'][0]['threshold']}: pick a value between 70 and 94")),
        ("verify", "Confirm the rule is Fired on vm-web02 only and the on-call address is notified",
         "Read the rule's state line in Monitor.",
         lambda st: al.ok(_mem_right(st)[0] and 70 <= float(st["monitor"]["alert_rules"][0]["threshold"]) <= 94, _mem_right(st)[1] or "Pick a threshold between 70 and 94")),
    ],
    constraints=[lambda st: al.ok(len(st["monitor"]["alert_rules"]) == 1 and st["monitor"]["alert_rules"][0]["enabled"] and len(st["monitor"]["alert_rules"][0]["scopes"]) == 3
                                  and st["monitor"]["alert_rules"][0]["metric"] == "Memory Used %", "The rule was disabled, replaced, narrowed or its metric changed"),
                 al.not_deleted("vm-web01", "vm-web02", "vm-web03")],
    limitations=al.LIMITS + ["Memory comes from a fixed workload figure divided by the VM size; the guest memory agent, dynamic thresholds and alert evaluation windows are not simulated."],
)


# ═══ az-disk-restore-snapshot-lun ═══════════════════════════════════════════════════════════════════════════════
def _setup_restore(st: dict) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-app", [])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-app", "10.10.2.0/24", "nsg-app")])
    vm = al.add_vm(st, "vm-app01", "10.10.2.4", vnet="vnet-prod", subnet="snet-app")
    al.add_disk(st, "app01-data", 256, "Premium_SSD_LRS", attached_to="vm-app01", tags={"env": "prod"})
    vm["data_disks"] = ["app01-data"]
    vm["data_disk_luns"] = {"app01-data": {"lun": 1, "caching": "None"}}
    st["snapshots"] = [
        {"id": "snap-0900", "name": "snap-data-0900", "source_disk": "app01-data", "size_gb": 256, "created": "2026-10-26T09:00:04Z", "resource_group": al.RG, "location": al.REGION, "tags": {}},
        {"id": "snap-1415", "name": "snap-data-1415", "source_disk": "app01-data", "size_gb": 256, "created": "2026-10-26T14:15:02Z", "resource_group": al.RG, "location": al.REGION, "tags": {}}]


def _restored(st: dict):
    return next((d for d in st["disks"] if d.get("source_snapshot") == "snap-data-0900" and d.get("attached_to") == "vm-app01"), None)


al.LABS.register(
    "az-disk-restore-snapshot-lun",
    title="Restore the Data Disk From the Right Snapshot at the Right LUN",
    ticket="A batch job at 13:40 corrupted the data on app01-data (vm-app01). Scheduled snapshots exist for 09:00 (snap-data-0900) and 14:15 (snap-data-1415). Restore the last good data; "
           "the application expects its data volume at LUN 1. Keep the corrupted disk for forensics.",
    setup=_setup_restore,
    tasks=[
        ("detach", "Detach the corrupted disk app01-data from vm-app01 (do not delete it)",
         "Disks > app01-data > Detach (az vm disk detach).",
         lambda st: al.ok(ops.disk_of(st, "app01-data") and ops.disk_of(st, "app01-data")["state"] == "Unattached", "app01-data is still attached to vm-app01 (or was deleted)")),
        ("create", "Create a new disk from the snapshot that predates the corruption (snap-data-0900)",
         "The 14:15 snapshot was taken after the 13:40 job, so it contains the corrupted data. Disks > Create disk from a snapshot.",
         lambda st: al.ok(any(d.get("source_snapshot") == "snap-data-0900" for d in st["disks"]), "No disk was created from snap-data-0900")),
        ("attach", "Attach the restored disk to vm-app01 at LUN 1",
         "Attach asks for a LUN: leaving it blank picks the next free one, which will not be 1 after the detach.",
         lambda st: al.ok(bool(_restored(st)) and (ops.vm_of(st, "vm-app01")["data_disk_luns"].get(_restored(st)["name"]) or {}).get("lun") == 1,
                          "The restored disk is not attached to vm-app01 at LUN 1")),
        ("verify", "End with the restored disk on LUN 1 and the corrupted disk kept for forensics",
         "Check the Disks table: restored disk Attached (LUN 1), app01-data Unattached.",
         lambda st: al.ok(bool(_restored(st)) and (ops.vm_of(st, "vm-app01")["data_disk_luns"].get(_restored(st)["name"]) or {}).get("lun") == 1
                          and ops.disk_of(st, "app01-data") and ops.disk_of(st, "app01-data")["state"] == "Unattached"
                          and not any(d.get("source_snapshot") == "snap-data-1415" and d.get("attached_to") for d in st["disks"]),
                          "The restored disk must be attached at LUN 1 with the corrupted disk detached and kept")),
    ],
    constraints=[lambda st: al.ok(bool(ops.disk_of(st, "app01-data")), "The corrupted disk was deleted: it must be kept for forensics"),
                 lambda st: al.ok(len(st["snapshots"]) >= 2 and all(any(s["name"] == n for s in st["snapshots"]) for n in ("snap-data-0900", "snap-data-1415")), "A scheduled snapshot was deleted"),
                 al.not_deleted("vm-app01")],
    limitations=al.LIMITS + ["Disk contents are not simulated: 'corrupted' is the ticket's fact and the correct snapshot is judged by its source snapshot name and creation time."],
)
