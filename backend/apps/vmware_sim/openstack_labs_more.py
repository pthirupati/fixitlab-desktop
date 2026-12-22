"""More graded OpenStack labs: security-group hygiene, floating-IP quota, Keystone on/off-boarding, building a tenant
network from nothing, router state, image and flavor limits, Cinder quota pressure, decommissioning, Heat updates,
host capacity and approved quota increases. Same contract as `openstack_labs_core` (state predicates over the world in
`openstack_world`, constraints for collateral damage). Everything is an in-memory model of 2024.1, not a deployment.
"""

from __future__ import annotations

import ipaddress

from . import openstack_world as W
from .openstack_labs import register
from .openstack_labs_core import (LIM, PROD, add_fip, fact, fresh, good_probe, host, inst, insts, need, remember_ids, sg,
                                  untouched, vol)

STRANGER = "198.51.100.9"
ADMIN_CTX = {"user": "admin", "project": PROD, "admin": True}


def failed_probe(state: dict, target: str) -> bool:
    return any((not p["ok"]) and p["dst"] == target for p in state["probes"])


def has_sg_rule_ids(state: dict, name: str) -> list[str]:
    return sorted(r["id"] for r in sg(state, name).get("rules", []))


def fip_of(state: dict, name: str, project: str = PROD) -> str:
    return inst(state, name, project).get("floating_ip") or ""


def world_open(state: dict, name: str, proto: str, port: int | None) -> bool:
    """Would the named instance accept proto/port from an arbitrary Internet address through its security groups?"""
    return W._sg_allows(state, inst(state, name), proto, port, STRANGER)


def world_ingress(state: dict, group: str, port: int) -> list[dict]:
    return [r for r in sg(state, group).get("rules", []) if r["direction"] == "ingress" and r["protocol"] in ("tcp", "any")
            and (r["protocol"] == "any" or r["port_min"] <= port <= r["port_max"])
            and ipaddress.ip_network(r["remote"], strict=False).prefixlen < 16]


# ── 1. wrong security group attached ────────────────────────────────────────

def _s_wrong_sg(state: dict) -> None:
    fresh(state)
    p = W.add_instance(state, "portal-01", "m1.small", "ubuntu-22.04", "private", project=PROD, host="compute-02", sgs=["default"])
    add_fip(state, "172.24.4.110", p)
    state["lab_facts"]["web_rules"] = has_sg_rule_ids(state, "web")
    state["lab_facts"]["default_rules"] = has_sg_rule_ids(state, "default")
    remember_ids(state, ["web-01", "portal-01"])
    W.refresh(state)


register(
    "os-sg-wrong-group-attached",
    title="portal-01 answers nobody: launched with the default security group",
    ticket="The new customer portal portal-01 has floating IP 172.24.4.110 but https from outside times out. The "
           "`web` security group already allows 80 and 443 and is used by web-01. Fix portal-01 without editing the "
           "shared groups (other servers depend on them) and without rebuilding the server.",
    setup=_s_wrong_sg,
    tasks=[
        ("reproduce", "A connectivity test from the bastion to 172.24.4.110 on tcp/443 has been run and failed",
         "From the cloud shell run `curl https://172.24.4.110/` (or the Operations > Diagnostics test) and read why it is dropped.",
         lambda s: need(failed_probe(s, "172.24.4.110"), "run a connectivity test against 172.24.4.110 first, so the failure reason is on record")),
        ("attach-group", "portal-01 has the web security group",
         "A running server can take another group: `openstack server add security group portal-01 web`.",
         lambda s: need("web" in inst(s, "portal-01").get("security_groups", []), "portal-01 still has only " + ",".join(inst(s, "portal-01").get("security_groups", [])))),
        ("verified", "https to 172.24.4.110 now answers from the bastion",
         "Repeat `curl https://172.24.4.110/` after the change.",
         lambda s: need("web" in inst(s, "portal-01").get("security_groups", []) and good_probe(s, "172.24.4.110", "tcp", 443),
                        "no successful https test against 172.24.4.110 since the group was attached")),
    ],
    constraints=[
        lambda s: need(has_sg_rule_ids(s, "web") == fact(s, "web_rules"), "the shared web security group was edited: attach it instead"),
        lambda s: need(has_sg_rule_ids(s, "default") == fact(s, "default_rules"), "the default security group was edited"),
        untouched(["web-01", "portal-01"]),
    ],
    limitations=[LIM, "Security groups are applied per server (not per port) and rules are matched on direction, protocol, ports and CIDR."],
)


# ── 2. database tier exposed ────────────────────────────────────────────────

def _s_db_exposed(state: dict) -> None:
    fresh(state)
    state["security_groups"].append({"id": W.uuid(), "name": "db", "project": PROD, "rules": [
        W._rule("egress", "any", None, None, "0.0.0.0/0"), W._rule("ingress", "tcp", 3306, 3306, "0.0.0.0/0")]})
    db = W.add_instance(state, "db-01", "m1.large", "ubuntu-22.04", "private", project=PROD, host="compute-03", sgs=["db"])
    app = W.add_instance(state, "app-01", "m1.medium", "ubuntu-22.04", "private", project=PROD, host="compute-02", sgs=["web"])
    add_fip(state, "172.24.4.120", db)
    state["lab_facts"]["app_ip"] = app["private_ip"]
    remember_ids(state, ["web-01", "app-01", "db-01"])
    W.refresh(state)


def _app_reaches_db(s: dict) -> bool:
    """app-01 gets in through a rule that is scoped to the application subnet (not 0.0.0.0/0)."""
    scoped = [r for r in sg(s, "db").get("rules", []) if r["direction"] == "ingress" and r["protocol"] == "tcp"
              and r["port_min"] <= 3306 <= r["port_max"] and ipaddress.ip_network(r["remote"], strict=False).prefixlen >= 24]
    return bool(scoped) and W._sg_allows(s, inst(s, "db-01"), "tcp", 3306, fact(s, "app_ip"))


register(
    "os-db-tier-exposed-to-internet",
    title="Security review: MySQL on db-01 is open to the whole Internet",
    ticket="The security scan found db-01 (MySQL 3306) reachable from anywhere through floating IP 172.24.4.120. The app "
           "server app-01 on the private network must keep working. Databases never get a public address and accept "
           "connections only from the application subnet 10.0.0.0/24. Do not rebuild or stop db-01.",
    setup=_s_db_exposed,
    tasks=[
        ("close-world", "No security group rule lets the Internet reach tcp/3306 on db-01",
         "`openstack security group rule list db` shows 3306 from 0.0.0.0/0. Delete that rule by its ID.",
         lambda s: need(not world_open(s, "db-01", "tcp", 3306), "db-01 still accepts 3306 from an arbitrary Internet address")),
        ("allow-app", "app-01 (10.0.0.0/24) can still reach db-01 on tcp/3306",
         "Add `openstack security group rule create --protocol tcp --dst-port 3306 --remote-ip 10.0.0.0/24 db` before or after the delete.",
         lambda s: need(_app_reaches_db(s), "the application server can no longer reach 3306 on db-01: add a rule for 10.0.0.0/24")),
        ("no-public-ip", "db-01 has no floating IP",
         "`openstack server remove floating ip db-01 172.24.4.120` and release the address with `openstack floating ip delete 172.24.4.120`.",
         lambda s: need(not fip_of(s, "db-01") and not any(f["address"] == "172.24.4.120" and f.get("instance") for f in s["floating_ips"]),
                        "db-01 still has a public floating IP")),
    ],
    constraints=[untouched(["web-01", "app-01", "db-01"]),
                 lambda s: need(world_open(s, "app-01", "tcp", 443), "the web tier lost its 443 rule")],
    limitations=[LIM, "Only inbound rules are evaluated: egress rules and remote-group references are not modelled."],
)


# ── 3. floating IP quota exhausted by leaked addresses ──────────────────────

def _s_fip_leak(state: dict) -> None:
    fresh(state)
    web = inst(state, "web-01")
    f0 = add_fip(state, "172.24.4.130", web)
    stale = [add_fip(state, "172.24.4.131"), add_fip(state, "172.24.4.132")]
    W.add_instance(state, "portal-02", "m1.small", "ubuntu-22.04", "private", project=PROD, host="compute-02", sgs=["web"])
    state["quotas"][PROD]["floatingips"] = 3
    state["lab_facts"].update(stale=[f["id"] for f in stale], live=f0["id"], quota=dict(state["quotas"][PROD]))
    remember_ids(state, ["web-01", "portal-02"])
    W.refresh(state)


register(
    "os-fip-quota-leaked-addresses",
    title="Cannot publish portal-02: floating IP quota full of unused addresses",
    ticket="portal-02 (security group web) needs a public address, but `floating ip create` fails with a quota error. "
           "The project quota is 3 floating IPs and finance will not raise it. web-01 uses 172.24.4.130; two other "
           "addresses are allocated to nothing. Free what is idle, publish portal-02 and prove https.",
    setup=_s_fip_leak,
    tasks=[
        ("release-idle", "At least one unassociated floating IP is released back to the pool",
         "`openstack floating ip list` shows addresses with no server; release one with `openstack floating ip delete <address>`.",
         lambda s: need(any(not any(f["id"] == i for f in s["floating_ips"]) for i in fact(s, "stale")), "both idle floating IPs are still allocated, so the quota is full")),
        ("publish", "portal-02 has a floating IP",
         "Allocate with `openstack floating ip create public`, then `openstack server add floating ip portal-02 <address>`.",
         lambda s: need(bool(fip_of(s, "portal-02")), "portal-02 has no floating IP")),
        ("verified", "https to portal-02's floating IP answers from the bastion",
         "Run `curl https://<portal-02 address>/` from the cloud shell.",
         lambda s: need(bool(fip_of(s, "portal-02")) and good_probe(s, fip_of(s, "portal-02"), "tcp", 443), "no successful https test against portal-02's floating IP")),
    ],
    constraints=[
        lambda s: need(any(f["id"] == fact(s, "live") and f.get("instance") == inst(s, "web-01").get("id") for f in s["floating_ips"]), "web-01's floating IP was released or moved"),
        lambda s: need(s["quotas"][PROD] == fact(s, "quota"), "the quota was changed: it is fixed for this ticket"),
    ],
    limitations=[LIM, "Floating IPs come from one flat pool (172.24.4.100-200); a released address can be reallocated at once."],
)


# ── 4. Keystone: offboarding a leaver ───────────────────────────────────────

def _s_offboard(state: dict) -> None:
    fresh(state)
    state["users"].append({"name": "jdoe", "default_project": PROD, "enabled": True})
    state["role_assignments"] += [{"user": "jdoe", "project": PROD, "role": "admin"},
                                  {"user": "jdoe", "project": "payments", "role": "member"},
                                  {"user": "jdoe", "project": "platform", "role": "member"}]
    state["lab_facts"]["others"] = [dict(a) for a in state["role_assignments"] if a["user"] != "jdoe"]
    W.refresh(state)


def _jdoe(s: dict) -> list[dict]:
    return [a for a in s["role_assignments"] if a["user"] == "jdoe"]


register(
    "os-keystone-offboard-leaver",
    title="Offboarding: jdoe left the company but still has admin on production",
    ticket="HR confirmed that jdoe left today. Audit found jdoe holds admin on fixitlab-prod and member on payments and "
           "platform. Remove every trace of access: no role anywhere and the account disabled so no token can be "
           "issued. Keep the account record for the audit trail and do not touch anyone else's access.",
    setup=_s_offboard,
    tasks=[
        ("revoke-admin", "jdoe has no admin role on any project",
         "`openstack role assignment list --user jdoe` then `openstack role remove --user jdoe --project fixitlab-prod admin`.",
         lambda s: need(not [a for a in _jdoe(s) if a["role"] == "admin"], "jdoe is still admin on " + ",".join(a["project"] for a in _jdoe(s) if a["role"] == "admin"))),
        ("revoke-rest", "jdoe has no role assignment at all",
         "Remove the remaining member roles on payments and platform the same way.",
         lambda s: need(not _jdoe(s), "jdoe still has " + ", ".join(f"{a['role']} on {a['project']}" for a in _jdoe(s)))),
        ("disable", "The account jdoe is disabled (and the roles are gone)",
         "`openstack user set --disable jdoe` stops new tokens from being issued.",
         lambda s: need(not _jdoe(s) and next((not u["enabled"] for u in s["users"] if u["name"] == "jdoe"), False), "jdoe is still enabled or still holds roles")),
    ],
    constraints=[
        lambda s: need([a for a in s["role_assignments"] if a["user"] != "jdoe"] == fact(s, "others"), "someone else's role assignment was changed"),
        lambda s: need(any(u["name"] == "jdoe" for u in s["users"]) and all(u["enabled"] for u in s["users"] if u["name"] != "jdoe"),
                       "the user record was lost or another account was disabled"),
    ],
    limitations=[LIM, "Disabling a user blocks new API calls at once; there are no tokens or application credentials to revoke in this model."],
)


# ── 5. Keystone: onboarding a team ──────────────────────────────────────────

APPROVED = {"instances": (6, 8), "cores": (24, 32), "ram_gb": (96, 128)}


def _s_onboard(state: dict) -> None:
    fresh(state)
    state["lab_facts"]["prod_quota"] = dict(state["quotas"][PROD])
    state["lab_facts"]["roles"] = [dict(a) for a in state["role_assignments"]]
    W.refresh(state)


def _ml_quota(s: dict) -> tuple[bool, str]:
    q = s["quotas"].get("ml-research")
    if not q:
        return False, "project ml-research does not exist yet"
    for k, (lo, hi) in APPROVED.items():
        if not lo <= q[k] <= hi:
            return False, f"{k} quota is {q[k]}: the approved range is {lo} to {hi}"
    return True, ""


def _carol_can_write(s: dict) -> bool:
    return W.authz(s, {"user": "carol", "project": "ml-research", "admin": False}, write=True) is None


register(
    "os-keystone-onboard-team",
    title="Onboard the ml-research team: project, user, role and approved quotas",
    ticket="Change CHG-5207 approves a new project ml-research for carol, who is the team lead. She gets member (not "
           "admin) in that project only. Approved quotas: at least 6 instances, 24 cores and 96 GiB RAM and no more "
           "than 8 instances, 32 cores and 128 GiB. Everything else keeps the defaults. Prove carol can work in the project.",
    setup=_s_onboard,
    tasks=[
        ("project", "Project ml-research exists", "`openstack project create ml-research` (requires admin).",
         lambda s: need(any(p["name"] == "ml-research" for p in s["projects"]), "project ml-research does not exist")),
        ("user-role", "User carol exists with the member role on ml-research",
         "`openstack user create --project ml-research carol` then `openstack role add --user carol --project ml-research member`.",
         lambda s: need(any(u["name"] == "carol" for u in s["users"]) and {"user": "carol", "project": "ml-research", "role": "member"} in s["role_assignments"],
                        "carol does not exist or does not have the member role on ml-research")),
        ("quota", "ml-research quotas are inside the approved range", "`openstack quota set --instances 6 --cores 24 --ram 98304 ml-research` (ram is in MiB).", _ml_quota),
        ("verified", "carol, signed in to ml-research, can create resources there",
         "Run `openstack server list --os-username carol --os-project-name ml-research`; the grader checks that her role allows writes.",
         lambda s: need(_carol_can_write(s) and _ml_quota(s)[0], "carol cannot yet write in ml-research with the approved quotas in place")),
    ],
    constraints=[
        lambda s: need(not [a for a in s["role_assignments"] if a["user"] == "carol" and (a["role"] == "admin" or a["project"] != "ml-research")], "carol holds a role she should not have"),
        lambda s: need(s["quotas"][PROD] == fact(s, "prod_quota"), "the production quota was changed"),
        lambda s: need([a for a in s["role_assignments"] if a["user"] != "carol"] == fact(s, "roles"), "another role assignment was changed"),
    ],
    limitations=[LIM, "Projects are created with default quotas (10 instances, 20 cores, 50 GiB RAM); there are no domains or groups in this model."],
)


# ── 6. build an isolated tier from nothing ──────────────────────────────────

def _app_net(s: dict) -> dict:
    return next((n for n in s["networks"] if n["name"] == "app-net" and n["project"] == PROD
                 and any(x["cidr"] == "10.20.0.0/24" for x in n["subnets"])), {})


def _app_router(s: dict) -> dict:
    nw = _app_net(s)
    names = {x["name"] for x in nw.get("subnets", [])}
    return next((r for r in s["routers"] if r["name"] == "app-router" and r["external_network"] == "public" and r["admin_state"]
                 and any(i["subnet"] in names for i in r["interfaces"])), {})


def _s_tier(state: dict) -> None:
    fresh(state)
    state["lab_facts"]["router1"] = [dict(i) for r in state["routers"] if r["name"] == "router1" for i in r["interfaces"]]
    state["lab_facts"]["web_rules"] = has_sg_rule_ids(state, "web")
    remember_ids(state, ["web-01"])
    W.refresh(state)


register(
    "os-network-build-app-tier",
    title="Build a new application tier network, router and public server from scratch",
    ticket="The payments API needs its own tier: network app-net with subnet 10.20.0.0/24, a router app-router that "
           "connects it to the public network, and a server app-01 (ubuntu-22.04, m1.small, security group web, key "
           "lab-key) on it with a floating IP. Prove https from outside. Do not reuse router1 or change its interfaces, "
           "and do not edit the shared web group.",
    setup=_s_tier,
    tasks=[
        ("network", "Network app-net exists with a 10.20.0.0/24 subnet",
         "`openstack network create app-net` then `openstack subnet create --network app-net --subnet-range 10.20.0.0/24 app-subnet`.",
         lambda s: need(bool(_app_net(s)), "no network app-net with subnet 10.20.0.0/24 in fixitlab-prod")),
        ("router", "Router app-router has the public gateway and an interface on the app-net subnet",
         "`openstack router create app-router`, `openstack router set --external-gateway public app-router`, `openstack router add subnet app-router app-subnet`.",
         lambda s: need(bool(_app_router(s)), "app-router is missing, has no public gateway, or has no interface on app-net's subnet")),
        ("server", "app-01 is ACTIVE on app-net with security group web and key lab-key",
         "`openstack server create --flavor m1.small --image ubuntu-22.04 --network app-net --security-group web --key-name lab-key app-01`.",
         lambda s: need(inst(s, "app-01").get("status") == "ACTIVE" and inst(s, "app-01").get("network") == "app-net" and "web" in inst(s, "app-01")["security_groups"]
                        and inst(s, "app-01").get("key_name") == "lab-key", "app-01 is not ACTIVE on app-net with group web and key lab-key")),
        ("publish", "app-01 has a floating IP", "`openstack floating ip create public` then `openstack server add floating ip app-01 <address>`.",
         lambda s: need(bool(fip_of(s, "app-01")) and bool(_app_router(s)), "app-01 has no floating IP (it needs a router first)")),
        ("verified", "https to app-01's floating IP answers from the bastion", "`curl https://<address>/` in the cloud shell.",
         lambda s: need(bool(fip_of(s, "app-01")) and good_probe(s, fip_of(s, "app-01"), "tcp", 443), "no successful https test against app-01's floating IP")),
    ],
    constraints=[
        lambda s: need([i for r in s["routers"] if r["name"] == "router1" for i in r["interfaces"]] == fact(s, "router1"), "router1's interfaces were changed"),
        lambda s: need(has_sg_rule_ids(s, "web") == fact(s, "web_rules"), "the shared web security group was edited"),
        untouched(["web-01"]),
    ],
    limitations=[LIM, "Subnets get the first address as gateway and a .10-.200 allocation pool; there are no ports, DNS servers or MTUs to set."],
)


# ── 7. router left administratively down ────────────────────────────────────

def _s_router_down(state: dict) -> None:
    fresh(state)
    add_fip(state, "172.24.4.100", inst(state, "web-01"))
    r = next(x for x in state["routers"] if x["name"] == "router1")
    r.update(admin_state=False, status="DOWN")
    state["lab_facts"]["rules"] = has_sg_rule_ids(state, "web")
    remember_ids(state, ["web-01"])
    W.refresh(state)


def _router1(s: dict) -> dict:
    return next((r for r in s["routers"] if r["name"] == "router1"), {})


register(
    "os-router-admin-down-maintenance",
    title="Everything behind router1 vanished after last night's maintenance",
    ticket="web-01 (floating IP 172.24.4.100, security group web) stopped answering https after change CHG-5120. The "
           "change is finished and the web group has not changed. Find what was left switched off and bring the site "
           "back without editing security groups or the router's gateway and interfaces.",
    setup=_s_router_down,
    tasks=[
        ("reproduce", "A test of https to 172.24.4.100 has failed and its reason is on record",
         "`curl https://172.24.4.100/` from the cloud shell: the reason names the layer that drops it.",
         lambda s: need(failed_probe(s, "172.24.4.100"), "run a connectivity test against 172.24.4.100 first")),
        ("router-up", "router1 is administratively up", "`openstack router show router1` reports status DOWN; `openstack router set --enable router1`.",
         lambda s: need(_router1(s).get("admin_state") is True, "router1 is still administratively down")),
        ("verified", "https to 172.24.4.100 answers from the bastion", "Repeat `curl https://172.24.4.100/`.",
         lambda s: need(_router1(s).get("admin_state") is True and good_probe(s, "172.24.4.100", "tcp", 443), "no successful https test since the router came back")),
    ],
    constraints=[
        lambda s: need(_router1(s).get("external_network") == "public" and len(_router1(s).get("interfaces", [])) == 1, "router1's gateway or interfaces were changed"),
        lambda s: need(has_sg_rule_ids(s, "web") == fact(s, "rules"), "the web security group was edited"),
        untouched(["web-01"]),
    ],
    limitations=[LIM, "Router admin state is a single flag; there are no HA routers, agents or namespaces."],
)


# ── 8. second subnet without a router interface ─────────────────────────────

def _s_second_subnet(state: dict) -> None:
    fresh(state)
    state["networks"].append(W.network("data-net", PROD, [W.subnet("data-subnet", "10.30.0.0/24")]))
    state["routers"].append({"id": W.uuid(), "name": "data-router", "project": PROD, "status": "ACTIVE", "external_network": "public",
                             "admin_state": True, "ha": False, "distributed": False, "interfaces": [], "routes": []})
    W.add_instance(state, "etl-01", "m1.small", "ubuntu-22.04", "data-net", project=PROD, host="compute-02", sgs=["web"])
    state["lab_facts"]["router1"] = [dict(i) for r in state["routers"] if r["name"] == "router1" for i in r["interfaces"]]
    remember_ids(state, ["web-01", "etl-01"])
    W.refresh(state)


def _data_router(s: dict) -> dict:
    return next((r for r in s["routers"] if r["name"] == "data-router"), {})


register(
    "os-router-interface-missing-data-net",
    title="etl-01 on data-net cannot get a floating IP: the router has no interface there",
    ticket="etl-01 lives on the new data-net (10.30.0.0/24). Associating a floating IP fails with 'External network "
           "public is not reachable from subnet data-subnet'. data-router already has the public gateway. Give etl-01 "
           "a public address and prove https; do not touch router1.",
    setup=_s_second_subnet,
    tasks=[
        ("interface", "data-router has an interface on data-subnet", "`openstack router show data-router` lists no interfaces: `openstack router add subnet data-router data-subnet`.",
         lambda s: need(any(i["subnet"] == "data-subnet" for i in _data_router(s).get("interfaces", [])), "data-router has no interface on data-subnet")),
        ("fip", "etl-01 has a floating IP", "`openstack floating ip create public`, then `openstack server add floating ip etl-01 <address>`.",
         lambda s: need(bool(fip_of(s, "etl-01")), "etl-01 has no floating IP")),
        ("verified", "https to etl-01's floating IP answers from the bastion", "`curl https://<address>/`.",
         lambda s: need(bool(fip_of(s, "etl-01")) and good_probe(s, fip_of(s, "etl-01"), "tcp", 443), "no successful https test against etl-01's floating IP")),
    ],
    constraints=[
        lambda s: need([i for r in s["routers"] if r["name"] == "router1" for i in r["interfaces"]] == fact(s, "router1"), "router1 was changed: the new subnet belongs on data-router"),
        untouched(["web-01", "etl-01"]),
    ],
    limitations=[LIM, "A floating IP can only be associated when a router with the external gateway has an interface on the server's subnet."],
)


# ── 9. image minimums vs flavor ─────────────────────────────────────────────

def _s_flavor(state: dict) -> None:
    fresh(state)
    state["images"].append({"id": W.uuid(), "name": "ubuntu-22.04-cuda", "status": "active", "size_gb": 22, "visibility": "public",
                            "owner": "admin", "min_disk": 40, "min_ram": 4096, "members": [], "disk_format": "qcow2"})
    state["lab_facts"]["image"] = (40, 4096)
    remember_ids(state, ["web-01"])
    W.refresh(state)


def _gpu(s: dict) -> dict:
    return inst(s, "gpu-prep-01")


register(
    "os-launch-flavor-below-image-minimum",
    title="gpu-prep-01 will not launch: 'Flavor's disk is too small for requested image'",
    ticket="Data science needs gpu-prep-01 from the image ubuntu-22.04-cuda on the private network with key lab-key. "
           "m1.small is rejected with 'Flavor's disk is too small for requested image'. Finance caps this team at "
           "m1.large: pick the smallest flavor that satisfies the image's minimum disk and RAM. Do not edit the image.",
    setup=_s_flavor,
    tasks=[
        ("launch", "gpu-prep-01 is ACTIVE from ubuntu-22.04-cuda", "`openstack image show ubuntu-22.04-cuda` lists min_disk 40 and min_ram 4096; `openstack flavor list` shows disk and RAM per flavor.",
         lambda s: need(_gpu(s).get("status") == "ACTIVE" and _gpu(s).get("image") == "ubuntu-22.04-cuda", "gpu-prep-01 is not ACTIVE from ubuntu-22.04-cuda")),
        ("right-size", "It uses m1.medium, the smallest flavor that fits (40 GiB disk, 4 GiB RAM)", "m1.small has 20 GiB disk; m1.medium has 40 GiB disk and 4 GiB RAM.",
         lambda s: need(_gpu(s).get("flavor") == "m1.medium", f"flavor is {_gpu(s).get('flavor')}: the smallest flavor that satisfies the image is m1.medium")),
        ("key", "gpu-prep-01 was launched with key pair lab-key on the private network",
         "`openstack server create --flavor m1.medium --image ubuntu-22.04-cuda --network private --key-name lab-key gpu-prep-01`.",
         lambda s: need(_gpu(s).get("key_name") == "lab-key" and _gpu(s).get("network") == "private" and _gpu(s).get("flavor") == "m1.medium", "gpu-prep-01 needs key lab-key on the private network and flavor m1.medium")),
    ],
    constraints=[
        lambda s: need(len(insts(s, "gpu-prep-01")) <= 1, "more than one gpu-prep-01 exists"),
        lambda s: need(any(im["name"] == "ubuntu-22.04-cuda" and [im["min_disk"], im["min_ram"]] == list(fact(s, "image")) for im in s["images"]), "the image was changed"),
        untouched(["web-01"]),
    ],
    limitations=[LIM, "Flavors are the five m1.* sizes; disk and RAM minimums are checked at the API as Nova does, nothing else about the image is."],
)


# ── 10. snapshots consume the Cinder quota ──────────────────────────────────

def _s_snapquota(state: dict) -> None:
    fresh(state)
    db = W.add_instance(state, "db-01", "m1.large", "ubuntu-22.04", "private", project=PROD, host="compute-03")
    data = W.add_volume(state, "db-data", 100, project=PROD, attach=db["id"])
    W.add_volume(state, "reports-old", 50, project=PROD)
    snaps = {}
    for name, day in (("nightly-1020", "20"), ("nightly-1021", "21"), ("nightly-1022", "22"), ("nightly-1023", "23"), ("pre-upgrade-q3", "01")):
        snaps[name] = W.add_snapshot(state, name, data, f"2026-10-{day}T02:00:00Z")["id"]
    state["quotas"][PROD]["gigabytes"] = 700
    state["lab_facts"].update(snaps=snaps, quota=dict(state["quotas"][PROD]), data_id=data["id"])
    remember_ids(state, ["web-01", "db-01"])
    W.refresh(state)


def _snap_present(s: dict, name: str) -> bool:
    return any(x["name"] == name for x in s["volume_snapshots"])


register(
    "os-cinder-snapshots-eat-quota",
    title="Cannot create the 200 GiB reports volume: snapshots fill the gigabytes quota",
    ticket="Creating the 200 GiB volume reports-2026 fails with 'exceeds allowed gigabytes quota' (limit 700). "
           "Snapshots count against that quota. Retention policy: keep the two newest nightly-* snapshots plus the "
           "named pre-upgrade-q3 snapshot, delete older nightly ones. Do not raise the quota or touch db-data.",
    setup=_s_snapquota,
    tasks=[
        ("prune", "The two oldest nightly snapshots (nightly-1020, nightly-1021) are deleted",
         "`openstack quota show` and `openstack volume snapshot list`; `openstack volume snapshot delete nightly-1020`.",
         lambda s: need(not _snap_present(s, "nightly-1020") and not _snap_present(s, "nightly-1021"), "nightly-1020 and nightly-1021 still hold quota")),
        ("create", "Volume reports-2026 (200 GiB) exists", "`openstack volume create --size 200 reports-2026` once there is room.",
         lambda s: need(any(v["name"] == "reports-2026" and v["size_gb"] == 200 for v in s["volumes"]), "reports-2026 does not exist")),
        ("verified", "The retention set is intact and the project is inside its gigabytes quota", "Run `openstack quota show` and `openstack volume snapshot list` to confirm.",
         lambda s: need(all(_snap_present(s, n) for n in ("nightly-1022", "nightly-1023", "pre-upgrade-q3")) and W.quota_usage(s, PROD)["gigabytes"] <= s["quotas"][PROD]["gigabytes"]
                        and any(v["name"] == "reports-2026" for v in s["volumes"]), "a protected snapshot is missing or the project is over quota")),
    ],
    constraints=[
        lambda s: need(s["quotas"][PROD] == fact(s, "quota"), "the quota was raised: it is fixed for this ticket"),
        lambda s: need(any(v["id"] == fact(s, "data_id") and v["status"] == "in-use" for v in s["volumes"]), "db-data was detached or deleted"),
        untouched(["web-01", "db-01"]),
    ],
    limitations=[LIM, "Snapshots are counted at their volume's full size (as with a thick-provisioned backend); there is no per-volume-type quota."],
)


# ── 11. decommission a server but keep its archive ──────────────────────────

def _s_decom(state: dict) -> None:
    fresh(state)
    old = W.add_instance(state, "old-batch", "m1.large", "ubuntu-22.04", "private", project=PROD, host="compute-03")
    arch = W.add_volume(state, "archive-2023", 200, project=PROD, attach=old["id"], device="/dev/vdb")
    W.add_volume(state, "scratch-tmp", 50, project=PROD, attach=old["id"], device="/dev/vdc")
    add_fip(state, "172.24.4.140", old)
    state["lab_facts"].update(arch_id=arch["id"])
    remember_ids(state, ["web-01"])
    W.refresh(state)


register(
    "os-decommission-keep-archive",
    title="Decommission old-batch but keep the 2023 archive volume for the auditors",
    ticket="old-batch is retired. Delete the server and release its floating IP 172.24.4.140 and delete the scratch-tmp "
           "volume. The audit team needs archive-2023 (200 GiB) kept intact and left detached and available. "
           "web-01 must not be touched.",
    setup=_s_decom,
    tasks=[
        ("server", "old-batch is deleted", "Deleting a server detaches its volumes: `openstack server delete old-batch`.",
         lambda s: need(not insts(s, "old-batch"), "old-batch still exists")),
        ("release-ip", "Floating IP 172.24.4.140 is released", "`openstack floating ip delete 172.24.4.140` (deleting the server left it allocated).",
         lambda s: need(not any(f["address"] == "172.24.4.140" for f in s["floating_ips"]), "172.24.4.140 is still allocated")),
        ("scratch", "scratch-tmp is deleted", "`openstack volume delete scratch-tmp` works once it is available.",
         lambda s: need(not vol(s, "scratch-tmp"), "scratch-tmp still exists")),
        ("archive", "archive-2023 still exists, is available and 200 GiB", "Check `openstack volume show archive-2023`.",
         lambda s: need(not insts(s, "old-batch") and any(v["id"] == fact(s, "arch_id") and v["status"] == "available" and v["size_gb"] == 200 for v in s["volumes"]),
                        "archive-2023 must exist, be 200 GiB and be available (detached) after the server is gone")),
    ],
    constraints=[untouched(["web-01"])],
    limitations=[LIM, "Volume contents are not modelled; 'intact' means the same volume ID and size survived."],
)


# ── 12. Heat: scale through the stack ───────────────────────────────────────

def _s_heat_scale(state: dict) -> None:
    fresh(state)
    W.a_create_stack(state, {"name": "shop"}, ADMIN_CTX)
    st = next(x for x in state["heat_stacks"] if x["name"] == "shop")
    state["lab_facts"]["stack_id"] = st["id"]
    remember_ids(state, ["web-01"])
    W.refresh(state)


def _shop(s: dict) -> dict:
    return next((x for x in s["heat_stacks"] if x["name"] == "shop"), {})


def _shop_server(s: dict) -> dict:
    return next((i for i in s["instances"] if i["id"] == _shop(s).get("server")), {})


register(
    "os-heat-scale-through-stack",
    title="Scale the shop stack to m1.large through Heat, not by hand",
    ticket="Stack shop runs one web server on m1.small and traffic has doubled. Move it to m1.large. The server belongs "
           "to the stack: changing it directly would drift from the template, so update the stack parameter and let "
           "Heat apply it. Keep the image, network and key pair as they are.",
    setup=_s_heat_scale,
    tasks=[
        ("param", "The stack's flavor parameter is m1.large", "`openstack stack show shop` lists the parameters; `openstack stack update shop --parameter flavor=m1.large`.",
         lambda s: need(_shop(s).get("parameters", {}).get("flavor") == "m1.large", f"stack flavor is {_shop(s).get('parameters', {}).get('flavor')}")),
        ("applied", "The stack is UPDATE_COMPLETE", "Read the status with `openstack stack list`.",
         lambda s: need(_shop(s).get("status") == "UPDATE_COMPLETE", f"stack status is {_shop(s).get('status')}")),
        ("verified", "The stack's server is ACTIVE on m1.large with the original image and key", "`openstack server list` shows shop-web_server.",
         lambda s: need(_shop(s).get("status") == "UPDATE_COMPLETE" and _shop_server(s).get("status") == "ACTIVE" and _shop_server(s).get("flavor") == "m1.large"
                        and _shop_server(s).get("image") == "ubuntu-22.04" and _shop_server(s).get("key_name") == "lab-key", "the stack's server is not ACTIVE on m1.large with the original image and key")),
    ],
    constraints=[
        lambda s: need(_shop(s).get("id") == fact(s, "stack_id"), "the stack was deleted and recreated"),
        untouched(["web-01"]),
    ],
    limitations=[LIM, "Heat is reduced to one OS::Nova::Server; an update replaces the server (new ID) instead of resizing it."],
)


# ── 13. resize needs capacity: make room first ──────────────────────────────

def _s_capacity(state: dict) -> None:
    fresh(state)
    for h in ("compute-01", "compute-02"):
        host(state, h)["ram_gb"] = 32
    host(state, "compute-03").update(status="disabled", disabled_reason="hardware RMA CHG-4502 (still open)")
    state["instances"] = []
    for n, fl in (("web-01", "m1.medium"), ("cache-01", "m1.xlarge"), ("batch-01", "m1.large")):
        W.add_instance(state, n, fl, "ubuntu-22.04", "private", project=PROD, host="compute-01", sgs=["web"])
    remember_ids(state, ["web-01", "cache-01", "batch-01"])
    W.refresh(state)


def _ram_ok(s: dict) -> bool:
    return all(W.host_usage(s, h["name"])[1] <= h["ram_gb"] for h in s["hosts"])


register(
    "os-resize-needs-host-capacity",
    title="Resize of web-01 to m1.xlarge fails: 'No valid host was found'",
    ticket="web-01 must become m1.xlarge before the sale. The resize is refused because compute-01 (32 GiB) is almost "
           "full with cache-01 and batch-01. compute-02 is empty; compute-03 is in an open RMA and stays disabled. "
           "Make room with live migration (no downtime for the other servers), then resize. Nothing may be deleted.",
    setup=_s_capacity,
    tasks=[
        ("room", "At least one server has been live-migrated off compute-01 and every server is ACTIVE", "`openstack hypervisor list` shows 28 of 32 GiB used; move one server: `openstack server migrate --live-migration --host compute-02 batch-01`.",
         lambda s: need(any(inst(s, n).get("host") != "compute-01" for n in ("web-01", "cache-01", "batch-01")) and all(i["status"] == "ACTIVE" for i in s["instances"]),
                        "every server is still on compute-01 (28 of 32 GiB used) or a migration is still running")),
        ("resize", "web-01 is m1.xlarge", "`openstack server resize --flavor m1.xlarge web-01`.",
         lambda s: need(inst(s, "web-01").get("flavor") == "m1.xlarge", f"web-01 is {inst(s, 'web-01').get('flavor')}")),
        ("verified", "All four servers are ACTIVE and no host is overcommitted on RAM", "Read `openstack hypervisor list`.",
         lambda s: need(inst(s, "web-01").get("flavor") == "m1.xlarge" and inst(s, "web-01").get("status") == "ACTIVE" and _ram_ok(s) and all(i["status"] == "ACTIVE" for i in s["instances"]),
                        "web-01 is not ACTIVE on m1.xlarge or a host is over its RAM")),
    ],
    constraints=[
        untouched(["web-01", "cache-01", "batch-01"]),
        lambda s: need(host(s, "compute-03").get("status") == "disabled", "compute-03 was re-enabled although its RMA is still open"),
    ],
    limitations=[LIM, "Resize is applied in place when the current host has room (no cold-migration confirm/revert step); live migration takes seconds."],
)


# ── 14. image published too widely ──────────────────────────────────────────

def _s_image_leak(state: dict) -> None:
    fresh(state)
    state["role_assignments"].append({"user": "deploy-bot", "project": "payments", "role": "member"})
    state["images"].append({"id": W.uuid(), "name": "payments-golden", "status": "active", "size_gb": 6, "visibility": "public",
                            "owner": PROD, "min_disk": 10, "min_ram": 512, "members": [], "disk_format": "qcow2"})
    W.refresh(state)


def _golden(s: dict) -> dict:
    return next((i for i in s["images"] if i["name"] == "payments-golden"), {})


register(
    "os-glance-public-image-leak",
    title="The licensed payments-golden image is public: restrict it to two projects",
    ticket="Legal found that payments-golden (licensed software) is visible to every project. Restrict it: only the "
           "payments and platform projects may use it, and both must accept the share (their own members do that: "
           "deploy-bot for payments, platform-svc for platform). analytics must not get it. Keep the image.",
    setup=_s_image_leak,
    tasks=[
        ("restrict", "payments-golden is no longer public or community", "`openstack image set --shared payments-golden`.",
         lambda s: need(_golden(s).get("visibility") == "shared", f"visibility is {_golden(s).get('visibility')}")),
        ("share", "payments and platform are image members", "`openstack image add project payments-golden payments` and the same for platform.",
         lambda s: need({m["project"] for m in _golden(s).get("members", [])} == {"payments", "platform"}, "members must be exactly payments and platform")),
        ("accept", "Both projects accepted the share", "Sign in as each project: `openstack image set --accept payments-golden --os-username deploy-bot --os-project-name payments`.",
         lambda s: need(_golden(s).get("visibility") == "shared" and len(_golden(s).get("members", [])) == 2 and all(m["status"] == "accepted" for m in _golden(s)["members"]),
                        "a member project has not accepted yet")),
    ],
    constraints=[
        lambda s: need(bool(_golden(s)) and _golden(s).get("owner") == PROD, "the image was deleted or its owner changed"),
        lambda s: need(not any(m["project"] == "analytics" for m in _golden(s).get("members", [])), "analytics was given the image"),
    ],
    limitations=[LIM, "Glance membership: only shared images take members; the member project accepts or rejects with its own credentials."],
)


# ── 15. security group audit ────────────────────────────────────────────────

def _s_sg_audit(state: dict) -> None:
    fresh(state)
    rules = [W._rule("egress", "any", None, None, "0.0.0.0/0")]
    rules += [W._rule("ingress", "tcp", p, p, "0.0.0.0/0") for p in (22, 80, 443, 3306, 8080)]
    state["security_groups"].append({"id": W.uuid(), "name": "app-tier", "project": PROD, "rules": rules})
    app = W.add_instance(state, "app-01", "m1.medium", "ubuntu-22.04", "private", project=PROD, host="compute-02", sgs=["app-tier"])
    add_fip(state, "172.24.4.150", app)
    remember_ids(state, ["web-01", "app-01"])
    W.refresh(state)


register(
    "os-sg-audit-harden-app-tier",
    title="Security audit: app-tier exposes SSH, MySQL and a debug port to the Internet",
    ticket="The audit of security group app-tier on app-01 (172.24.4.150) found five rules open to 0.0.0.0/0: 22, 80, "
           "443, 3306 and 8080. Policy: 80 and 443 stay public; SSH only from the management network "
           "203.0.113.0/24; MySQL is internal-only and nothing needs it on this server; the 8080 debug listener must "
           "not be reachable at all. Operations must still SSH from the bastion.",
    setup=_s_sg_audit,
    tasks=[
        ("ssh", "SSH is allowed from the management network only", "`openstack security group rule list app-tier`, delete the 22 rule for 0.0.0.0/0 and add one with --remote-ip 203.0.113.0/24.",
         lambda s: need(not world_open(s, "app-01", "tcp", 22) and W._sg_allows(s, inst(s, "app-01"), "tcp", 22, W.BASTION_IP), "SSH must work from 203.0.113.10 but not from the Internet")),
        ("mysql", "tcp/3306 is closed to the Internet", "Delete the 3306 rule by its ID.",
         lambda s: need(not world_open(s, "app-01", "tcp", 3306), "3306 is still reachable from the Internet")),
        ("debug", "tcp/8080 is closed to the Internet", "Delete the 8080 rule by its ID.",
         lambda s: need(not world_open(s, "app-01", "tcp", 8080), "8080 is still reachable from the Internet")),
        ("verified", "From the bastion, ssh and https to 172.24.4.150 succeed", "Run `ssh ubuntu@172.24.4.150` and `curl https://172.24.4.150/` in the shell.",
         lambda s: need(good_probe(s, "172.24.4.150", "tcp", 22) and good_probe(s, "172.24.4.150", "tcp", 443) and not world_open(s, "app-01", "tcp", 22)
                        and not world_open(s, "app-01", "tcp", 3306) and not world_open(s, "app-01", "tcp", 8080), "both a successful ssh and https test from the bastion are needed, with the three ports closed")),
    ],
    constraints=[
        lambda s: need(world_open(s, "app-01", "tcp", 80) and world_open(s, "app-01", "tcp", 443), "the public web ports 80/443 must stay open"),
        untouched(["web-01", "app-01"]),
    ],
    limitations=[LIM, "Rules are matched by direction, protocol, port range and CIDR; remote groups, IPv6 and egress filtering are not modelled."],
)


# ── 16. approved quota increase ─────────────────────────────────────────────

def _s_quota_up(state: dict) -> None:
    fresh(state)
    state["instances"] = []
    for n in range(1, 6):
        W.add_instance(state, f"svc-0{n}", "m1.medium", "ubuntu-22.04", "private", project=PROD, host=f"compute-0{(n % 3) + 1}", sgs=["web"])
    state["quotas"][PROD].update(instances=6, cores=16, ram_gb=64)
    state["lab_facts"]["quota"] = dict(state["quotas"][PROD])
    remember_ids(state, [f"svc-0{n}" for n in range(1, 6)])
    W.refresh(state)


WORKERS = [f"worker-{n}" for n in range(1, 5)]


def _workers_active(s: dict) -> tuple[bool, str]:
    for n in WORKERS:
        i = inst(s, n)
        if not i:
            return False, f"{n} has not been launched (the API rejects it while the quota is too low)"
        if i["status"] != "ACTIVE" or i["flavor"] != "m1.large":
            return False, f"{n} must be ACTIVE on m1.large; it is {i['status']} on {i['flavor']}"
    return True, ""


register(
    "os-quota-approved-increase",
    title="Approved capacity request: raise the quota, then launch four m1.large workers",
    ticket="Change CHG-5311 approves four m1.large workers (worker-1 to worker-4, ubuntu-22.04, private network, "
           "security group web) for fixitlab-prod. The project has 5 of 6 instances and 10 of 16 cores used. As cloud "
           "admin raise the instances and cores quotas to what the workers need, but never above the approved "
           "ceiling (12 instances, 48 cores) and never unlimited. Do not touch any other quota.",
    setup=_s_quota_up,
    tasks=[
        ("raise", "Instances quota is at least 9 and cores at least 26, within the approved ceiling", "`openstack quota show fixitlab-prod`; then `openstack quota set --instances 12 --cores 32 fixitlab-prod`.",
         lambda s: need(9 <= s["quotas"][PROD]["instances"] <= 12 and 26 <= s["quotas"][PROD]["cores"] <= 48, f"quota is {s['quotas'][PROD]['instances']} instances / {s['quotas'][PROD]['cores']} cores; needs 9-12 and 26-48")),
        ("launch", "worker-1 to worker-4 are ACTIVE on m1.large", "`openstack server create --flavor m1.large --image ubuntu-22.04 --network private --security-group web worker-1` and so on.", _workers_active),
        ("verified", "The project is inside every quota", "Read `openstack quota show` to confirm usage is within limits.",
         lambda s: (lambda r: r if not r[0] else need(all(W.quota_usage(s, PROD)[k] <= s["quotas"][PROD][k] for k in ("instances", "cores", "ram_gb")), "usage exceeds a quota"))(_workers_active(s))),
    ],
    constraints=[
        lambda s: need(all(s["quotas"][PROD][k] == fact(s, "quota")[k] for k in ("ram_gb", "volumes", "gigabytes", "floatingips")), "an unrelated quota was changed"),
        lambda s: need(s["quotas"][PROD]["instances"] <= 12 and s["quotas"][PROD]["cores"] <= 48 and s["quotas"][PROD]["instances"] > 0, "the quota exceeds the approved ceiling or was made unlimited"),
        untouched([f"svc-0{n}" for n in range(1, 6)]),
    ],
    limitations=[LIM, "Quota is enforced at the API only for instances, cores, RAM, volumes, gigabytes and floating IPs; there are no per-flavor or per-host limits."],
)


# ── 17. key pair missing at launch ──────────────────────────────────────────

def _s_keypair(state: dict) -> None:
    fresh(state)
    add_fip(state, "172.24.4.160")
    remember_ids(state, ["web-01"])
    W.refresh(state)


register(
    "os-keypair-missing-at-launch",
    title="Launch of app-04 fails with 'Invalid key_name provided'",
    ticket="The deployment pipeline launches app-04 with key pair deploy-2026 and gets 'Invalid key_name provided'. "
           "Register the key pair, launch app-04 (m1.small, ubuntu-22.04, private, security group web) with it and "
           "publish it on the pre-allocated floating IP 172.24.4.160. Prove https.",
    setup=_s_keypair,
    tasks=[
        ("key", "Key pair deploy-2026 exists", "`openstack keypair list` has only lab-key; `openstack keypair create deploy-2026`.",
         lambda s: need(any(k["name"] == "deploy-2026" for k in s["keypairs"]), "key pair deploy-2026 is not registered")),
        ("launch", "app-04 is ACTIVE with key deploy-2026 and security group web", "`openstack server create --flavor m1.small --image ubuntu-22.04 --network private --security-group web --key-name deploy-2026 app-04`.",
         lambda s: need(inst(s, "app-04").get("status") == "ACTIVE" and inst(s, "app-04").get("key_name") == "deploy-2026" and "web" in inst(s, "app-04")["security_groups"],
                        "app-04 is not ACTIVE with key deploy-2026 and security group web")),
        ("publish", "172.24.4.160 is associated with app-04", "`openstack server add floating ip app-04 172.24.4.160`.",
         lambda s: need(fip_of(s, "app-04") == "172.24.4.160", "172.24.4.160 is not associated with app-04")),
        ("verified", "https to 172.24.4.160 answers from the bastion", "`curl https://172.24.4.160/`.",
         lambda s: need(fip_of(s, "app-04") == "172.24.4.160" and good_probe(s, "172.24.4.160", "tcp", 443), "no successful https test against 172.24.4.160")),
    ],
    constraints=[
        lambda s: need(any(k["name"] == "lab-key" for k in s["keypairs"]), "the existing lab-key key pair was deleted"),
        lambda s: need(len(s["floating_ips"]) == 1, "extra floating IPs were allocated: use the pre-allocated one"),
        untouched(["web-01"]),
    ],
    limitations=[LIM, "A key pair is only a registered name and fingerprint: no key material is generated and ssh does not authenticate with it."],
)
