"""The graded OpenStack labs. Each plants a fault in `openstack_world` and grades the resulting cloud state.

Modelled vs real (also stated in every scenario's `limitations`): an in-memory model of release 2024.1, not a real
deployment. Quota is enforced at the API (403, nothing created); a failed scheduling leaves an ERROR instance that still
counts against quota; Cinder extends only `available` volumes (newer drivers can extend in-use volumes with API
microversion 3.42, this model does not); the guest filesystem inside an instance is not modelled; Glance membership needs a
`shared` image whose member project accepts; Heat is reduced to one OS::Nova::Server whose parameters are validated.
"""

from __future__ import annotations

import ipaddress

from . import openstack_world as W
from .openstack_labs import register

PROD = "fixitlab-prod"
LIM = ("A training model of OpenStack 2024.1 in memory: no hypervisor, message bus or real network path, and it was "
       "never compared with a live deployment. Build and migration times are seconds.")


# ── helpers ─────────────────────────────────────────────────────────────────

def insts(state: dict, name: str, project: str = PROD) -> list[dict]:
    return [i for i in state["instances"] if i["name"] == name and i["project"] == project]


def inst(state: dict, name: str, project: str = PROD) -> dict:
    found = insts(state, name, project)
    return found[0] if found else {}


def by_id(state: dict, ident: str) -> dict:
    return next((i for i in state["instances"] if i["id"] == ident), {})


def vol(state: dict, name: str, project: str = PROD) -> list[dict]:
    return [v for v in state["volumes"] if v["name"] == name and v["project"] == project]


def sg(state: dict, name: str, project: str = PROD) -> dict:
    return next((s for s in state["security_groups"] if s["name"] == name and s["project"] == project), {})


def host(state: dict, name: str) -> dict:
    return W.find_host(state, name) or {}


def fact(state: dict, key: str):
    return state.get("lab_facts", {}).get(key)


def need(cond: bool, why: str) -> tuple[bool, str]:
    return (True, "") if cond else (False, why)


def untouched(names: list[str], project: str = PROD):
    """Constraint: these instances still exist with their original ids and are ACTIVE."""
    def pred(state: dict) -> tuple[bool, str]:
        ids = fact(state, "ids") or {}
        for n in names:
            cur = inst(state, n, project)
            if not cur or cur["id"] != ids.get(n):
                return False, f"{n} was deleted or rebuilt — only the faulted resources may be touched"
            if cur["status"] != "ACTIVE":
                return False, f"{n} is {cur['status']} — it must stay ACTIVE"
        return True, ""
    return pred


def remember_ids(state: dict, names: list[str], project: str = PROD) -> None:
    state["lab_facts"].setdefault("ids", {}).update({n: inst(state, n, project)["id"] for n in names})


def project_basics(state: dict, project: str, net: str, cidr: str) -> dict:
    nw = W.network(net, project, [W.subnet(f"{net}-subnet", cidr)])
    state["networks"].append(nw)
    state["routers"].append({"id": W.uuid(), "name": f"{project}-router", "project": project, "status": "ACTIVE",
                             "external_network": "public", "admin_state": True, "ha": False, "distributed": False,
                             "interfaces": [{"subnet": f"{net}-subnet", "ip": nw["subnets"][0]["gateway"]}], "routes": []})
    state["security_groups"].append({"id": W.uuid(), "name": "default", "project": project,
                                     "rules": [W._rule("egress", "any", None, None, "0.0.0.0/0")]})
    return nw


def add_fip(state: dict, address: str, instance: dict | None = None, project: str = PROD) -> dict:
    f = {"id": W.uuid(), "address": address, "pool": "public", "status": "ACTIVE" if instance else "DOWN",
         "instance": instance["id"] if instance else None, "project": project}
    state["floating_ips"].append(f)
    return f


def good_probe(state: dict, target: str, proto: str, port: int | None) -> bool:
    return any(p["ok"] and p["dst"] == target and p["protocol"] == proto and p.get("port") == port for p in state["probes"])


def fresh(state: dict) -> None:
    W.base_world(state)


# ── 1. quota exceeded ───────────────────────────────────────────────────────

def _s_quota(state: dict) -> None:
    fresh(state)
    W.add_instance(state, "web-02", "m1.medium", "ubuntu-22.04", "private", project=PROD, host="compute-02", sgs=["web"])
    for n in (1, 2, 3):
        W.add_instance(state, f"tmp-bench-{n}", "m1.large", "ubuntu-22.04", "private", project=PROD, host="compute-03",
                       created_by="perf-team")
    state["quotas"][PROD].update(instances=6, cores=16, ram_gb=64)
    state["lab_facts"]["quota"] = dict(state["quotas"][PROD])
    remember_ids(state, ["web-01", "web-02"])
    W.refresh(state)


def _app(name: str):
    def pred(state: dict) -> tuple[bool, str]:
        i = inst(state, name)
        if not i:
            return False, f"{name} does not exist yet — launching it is rejected while the project is over quota"
        if i["status"] == "ERROR":
            return False, f"{name} is in ERROR: {(i.get('fault') or {}).get('message', '')}"
        ok_ = (i["status"] == "ACTIVE" and i["flavor"] == "m1.medium" and i["image"] == "ubuntu-22.04"
               and i["network"] == "private" and "web" in i["security_groups"])
        return need(ok_, f"{name} must be ACTIVE (m1.medium, ubuntu-22.04, private network, security group web); it is {i['status']}")
    return pred


register(
    "os-quota-exceeded-launch-rejected",
    title="Launch rejected: project quota exhausted by forgotten benchmark servers",
    ticket="Release 4.2 needs app-02 and app-03 (m1.medium, ubuntu-22.04, private network, security group web) in "
           "fixitlab-prod. Every launch is rejected with 'Quota exceeded'. The performance team confirmed their "
           "tmp-bench-* servers are finished and disposable. Quotas are set by finance: do not raise them, and do not "
           "touch the production web servers.",
    setup=_s_quota,
    tasks=[
        ("bench-gone", "The finished tmp-bench-* servers are deleted", "Find what uses the cores with `openstack quota show` and `openstack server list`, then delete only the tmp-bench servers.",
         lambda s: need(not [i for i in s["instances"] if i["name"].startswith("tmp-bench-")], "tmp-bench servers still exist and hold the project's cores")),
        ("app-02", "app-02 is ACTIVE", "Launch app-02 (m1.medium, ubuntu-22.04, network private, security group web) once quota is free.", _app("app-02")),
        ("app-03", "app-03 is ACTIVE and the project is inside its quota", "Launch app-03 the same way.",
         lambda s: (lambda r: r if not r[0] else need(W.quota_usage(s, PROD)["cores"] <= s["quotas"][PROD]["cores"], "project is over its cores quota"))(_app("app-03")(s))),
    ],
    constraints=[
        untouched(["web-01", "web-02"]),
        lambda s: need(s["quotas"][PROD] == fact(s, "quota"), "the project quota was changed — quotas are fixed by finance for this ticket"),
    ],
    limitations=[LIM, "Quota is checked at the API like real Nova (HTTP 403, no instance is created). Delete of an instance is immediate."],
)


# ── 2. security group blocks ssh / icmp ─────────────────────────────────────

def _s_sg(state: dict) -> None:
    fresh(state)
    web = inst(state, "web-01")
    add_fip(state, "172.24.4.100", web)
    sg(state, "web")["rules"].append(W._rule("ingress", "tcp", 22, 22, "10.9.9.0/24"))
    W.refresh(state)
    remember_ids(state, ["web-01"])


def _mgmt_rule(state: dict, proto: str, port: int | None) -> dict | None:
    for r in sg(state, "web").get("rules", []):
        if r["direction"] != "ingress" or r["protocol"] != proto:
            continue
        net = ipaddress.ip_network(r["remote"], strict=False)
        if not net.subnet_of(ipaddress.ip_network(W.MGMT_CIDR)):
            continue
        if proto == "icmp" or (r["port_min"] <= port <= r["port_max"]):
            return r
    return None


def _no_world_admin(state: dict) -> tuple[bool, str]:
    for r in sg(state, "web").get("rules", []):
        if r["direction"] != "ingress":
            continue
        wide = ipaddress.ip_network(r["remote"], strict=False).prefixlen < 24
        if wide and (r["protocol"] in ("any", "icmp") or (r["protocol"] == "tcp" and r["port_min"] <= 22 <= r["port_max"])):
            return False, f"rule {r['protocol']} {r['port_min'] or ''} from {r['remote']} exposes management access to far more than the management network"
    return True, ""


register(
    "os-sg-ssh-icmp-blocked",
    title="web-01 unreachable from the bastion: security group drops SSH and ping",
    ticket="web-01 has floating IP 172.24.4.100 but the operations bastion (203.0.113.10, management network "
           "203.0.113.0/24) cannot SSH to it or ping it. Web traffic on 80/443 works and must keep working. Policy: SSH "
           "and ICMP may only be allowed from the management network, never from the whole internet. Prove the access "
           "works from the bastion.",
    setup=_s_sg,
    tasks=[
        ("ssh-rule", "The web security group allows SSH only from the management network",
         "Look at `openstack security group rule list web`; the SSH rule is for an old network. Add tcp/22 from 203.0.113.0/24.",
         lambda s: need(_mgmt_rule(s, "tcp", 22) is not None, "no ingress tcp/22 rule limited to 203.0.113.0/24 exists on security group web")),
        ("icmp-rule", "The web security group allows ICMP echo only from the management network",
         "Add an ICMP ingress rule with --remote-ip 203.0.113.0/24.",
         lambda s: need(_mgmt_rule(s, "icmp", None) is not None, "no ingress icmp rule limited to 203.0.113.0/24 exists on security group web")),
        ("verified", "SSH and ping from the bastion to 172.24.4.100 succeed",
         "From the bastion shell run `ssh ubuntu@172.24.4.100` and `ping 172.24.4.100` and read the result.",
         lambda s: (lambda a, b: need(a[0] and b[0] and good_probe(s, "172.24.4.100", "tcp", 22) and good_probe(s, "172.24.4.100", "icmp", None),
                                      a[1] if not a[0] else (b[1] if not b[0] else "run ssh and ping from the bastion to prove it")))(
             W.reach(s, W.BASTION_IP, "172.24.4.100", "tcp", 22), W.reach(s, W.BASTION_IP, "172.24.4.100", "icmp", None))),
    ],
    constraints=[
        _no_world_admin,
        lambda s: need(W.reach(s, "198.51.100.7", "172.24.4.100", "tcp", 443)[0], "web traffic on tcp/443 no longer reaches web-01"),
        untouched(["web-01"]),
    ],
    limitations=[LIM, "Reachability is computed from the floating IP, router, and security-group rules; guest firewalls and sshd are not modelled."],
)


# ── 3. floating ip with no route to the external network ────────────────────

def _s_fip(state: dict) -> None:
    fresh(state)
    state["routers"] = []
    state["networks"] = [n for n in state["networks"] if n["name"] != "private"]
    state["instances"] = []
    legacy = W.network("legacy-net", PROD, [W.subnet("legacy-subnet", "10.99.0.0/24")])
    app = W.network("app-net", PROD, [W.subnet("app-subnet", "10.30.0.0/24")])
    state["networks"] += [legacy, app]
    state["routers"].append({"id": W.uuid(), "name": "edge-router", "project": PROD, "status": "ACTIVE",
                             "external_network": None, "admin_state": True, "ha": False, "distributed": False,
                             "interfaces": [{"subnet": "legacy-subnet", "ip": "10.99.0.1"}], "routes": []})
    W.add_instance(state, "app-01", "m1.medium", "ubuntu-22.04", "app-net", project=PROD, host="compute-01", sgs=["web"])
    add_fip(state, "172.24.4.120")
    remember_ids(state, ["app-01"])
    W.refresh(state)


def _edge(s: dict) -> dict:
    return next((r for r in s["routers"] if r["name"] == "edge-router"), {})


register(
    "os-floating-ip-no-external-route",
    title="Floating IP will not associate: router has no gateway and the wrong subnet",
    ticket="app-01 (network app-net, subnet app-subnet) must be published on the already-allocated floating IP "
           "172.24.4.120 on port 443. Associating it fails with 'External network is not reachable from subnet'. The "
           "only router is edge-router. Do not allocate extra floating IPs (quota) and do not break the legacy-subnet "
           "interface other tenants use.",
    setup=_s_fip,
    tasks=[
        ("gateway", "edge-router has its external gateway set to the public network", "`openstack router show edge-router` shows no external gateway; set one with `openstack router set --external-gateway public edge-router`.",
         lambda s: need(_edge(s).get("external_network") == "public", "edge-router has no external gateway on the public network")),
        ("interface", "edge-router has an interface on app-subnet", "A router only forwards for subnets it has an interface on: `openstack router add subnet edge-router app-subnet`.",
         lambda s: need(any(x["subnet"] == "app-subnet" for x in _edge(s).get("interfaces", [])), "edge-router has no interface on app-subnet")),
        ("associate", "Floating IP 172.24.4.120 is associated with app-01", "`openstack server add floating ip app-01 172.24.4.120` once the router path exists.",
         lambda s: need(any(f["address"] == "172.24.4.120" and f["instance"] == inst(s, "app-01").get("id") for f in s["floating_ips"]),
                        "172.24.4.120 is not associated with app-01")),
        ("reachable", "https to 172.24.4.120 from outside reaches app-01", "From the bastion run `curl https://172.24.4.120/` and read the result.",
         lambda s: (lambda r: need(r[0] and good_probe(s, "172.24.4.120", "tcp", 443), r[1] if not r[0] else "run curl from the bastion to prove it"))(
             W.reach(s, W.BASTION_IP, "172.24.4.120", "tcp", 443))),
    ],
    constraints=[
        lambda s: need(len([f for f in s["floating_ips"] if f["project"] == PROD]) <= 1, "extra floating IPs were allocated"),
        lambda s: need(any(x["subnet"] == "legacy-subnet" for x in _edge(s).get("interfaces", [])), "the legacy-subnet interface was removed"),
        untouched(["app-01"]),
    ],
    limitations=[LIM, "One router per subnet, no NAT detail: a floating IP works when a router with an external gateway on its pool has an interface on the server's subnet."],
)


# ── 4. cinder extend (volume must be available) ─────────────────────────────

def _s_extend(state: dict) -> None:
    fresh(state)
    db = W.add_instance(state, "db-01", "m1.large", "ubuntu-22.04", "private", project=PROD, host="compute-01")
    v = W.add_volume(state, "vol-pgdata", 20, project=PROD, attach=db["id"])
    state["lab_facts"]["vol_id"] = v["id"]
    remember_ids(state, ["db-01"])
    W.refresh(state)


def _pg(s: dict) -> dict:
    return next((v for v in s["volumes"] if v["id"] == fact(s, "vol_id")), {})


def _pg_snap(s: dict) -> bool:
    return any(x["volume_id"] == fact(s, "vol_id") and not x.get("seed") and x["status"] == "available" for x in s["volume_snapshots"])


register(
    "os-cinder-extend-attached-volume",
    title="Database volume is full: snapshot, extend to 50 GiB and reattach",
    ticket="vol-pgdata (20 GiB, attached to db-01 at /dev/vdb) is out of space. Grow it to at least 50 GiB and leave it "
           "attached to db-01 at /dev/vdb. Take a safety snapshot first. Keep the same volume (its data must survive: "
           "no delete and recreate) and keep db-01 running.",
    setup=_s_extend,
    tasks=[
        ("snapshot", "A safety snapshot of vol-pgdata exists", "The volume is in-use, so a snapshot needs `openstack volume snapshot create --volume vol-pgdata --force <name>`.",
         lambda s: need(_pg_snap(s), "there is no new snapshot of vol-pgdata")),
        ("extend", "vol-pgdata is at least 50 GiB", "`openstack volume set --size 50 vol-pgdata` is refused while it is in-use: detach it first.",
         lambda s: need(_pg(s).get("size_gb", 0) >= 50, f"vol-pgdata is {_pg(s).get('size_gb')} GiB — it must be at least 50 GiB")),
        ("reattach", "vol-pgdata is attached to db-01 at /dev/vdb again, grown and with its snapshot taken", "`openstack server add volume db-01 vol-pgdata --device /dev/vdb`.",
         lambda s: need(_pg(s).get("size_gb", 0) >= 50 and _pg_snap(s) and _pg(s).get("status") == "in-use"
                        and _pg(s).get("attached_to") == inst(s, "db-01").get("id") and _pg(s).get("device") == "/dev/vdb",
                        "vol-pgdata must be extended, snapshotted, and in-use on db-01 at /dev/vdb")),
    ],
    constraints=[
        lambda s: need(bool(_pg(s)), "vol-pgdata was deleted — its data is gone"),
        untouched(["db-01"]),
    ],
    limitations=[LIM, "Extend needs an `available` volume; newer drivers can extend in-use volumes (API microversion 3.42). Growing the filesystem inside db-01 is not modelled."],
)


# ── 5. snapshot restore after corruption ────────────────────────────────────

def _s_restore(state: dict) -> None:
    fresh(state)
    app = W.add_instance(state, "app-01", "m1.medium", "ubuntu-22.04", "private", project=PROD, host="compute-01")
    v = W.add_volume(state, "vol-app-data", 30, project=PROD, attach=app["id"])
    ids = {}
    for name, ts in (("snap-app-0600", "2026-10-26T06:00:00Z"), ("snap-app-1300", "2026-10-26T13:00:00Z"),
                     ("snap-app-1415", "2026-10-26T14:15:00Z")):
        ids[name] = W.add_snapshot(state, name, v, ts)["id"]
    state["lab_facts"].update(vol_id=v["id"], snaps=ids)
    remember_ids(state, ["app-01"])
    W.refresh(state)


def _restored(s: dict) -> dict:
    good = fact(s, "snaps")["snap-app-1300"]
    return next((v for v in s["volumes"] if v.get("source_snapshot") == good and v["id"] != fact(s, "vol_id")), {})


register(
    "os-cinder-snapshot-restore-corruption",
    title="Bad schema migration corrupted vol-app-data: restore the last good snapshot",
    ticket="At 14:00 an upgrade ran on app-01 and at 14:05 its schema migration corrupted vol-app-data. Snapshots exist "
           "from 06:00, 13:00 and 14:15. Restore from the most recent snapshot taken BEFORE the upgrade into a new "
           "volume and attach it to app-01 at /dev/vdb. Keep the corrupted volume (detached) for forensics and do not "
           "delete any snapshot.",
    setup=_s_restore,
    tasks=[
        ("restore", "A new volume exists, created from the last pre-upgrade snapshot (snap-app-1300)", "Compare `openstack volume snapshot list` times with the 14:00 upgrade; create the volume with `openstack volume create --snapshot <good> --size 30 <name>`.",
         lambda s: need(bool(_restored(s)), "no new volume was created from snap-app-1300 (check which snapshot predates the 14:00 upgrade)")),
        ("detach", "The corrupted vol-app-data is detached but still exists", "A device name can only be used once on a server: `openstack server remove volume app-01 vol-app-data`.",
         lambda s: need(any(v["id"] == fact(s, "vol_id") and v["status"] == "available" for v in s["volumes"]), "vol-app-data is still attached to app-01 (or was deleted)")),
        ("attach", "The restored volume is attached to app-01 at /dev/vdb", "`openstack server add volume app-01 <restored> --device /dev/vdb`.",
         lambda s: need(bool(_restored(s)) and _restored(s)["status"] == "in-use" and _restored(s)["attached_to"] == inst(s, "app-01").get("id")
                        and _restored(s)["device"] == "/dev/vdb" and any(v["id"] == fact(s, "vol_id") and v["status"] == "available" for v in s["volumes"]),
                        "the restored volume must be in-use on app-01 at /dev/vdb with the corrupted one detached")),
    ],
    constraints=[
        lambda s: need(any(v["id"] == fact(s, "vol_id") for v in s["volumes"]), "the corrupted volume was deleted — it must be kept for forensics"),
        lambda s: need(all(any(x["id"] == i for x in s["volume_snapshots"]) for i in fact(s, "snaps").values()), "a snapshot was deleted"),
        untouched(["app-01"]),
    ],
    limitations=[LIM, "Data on volumes is not modelled: the restored volume is 'good' because it descends from the right snapshot."],
)


# ── 6. neutron subnet gateway / dhcp pool ───────────────────────────────────

def _s_subnet(state: dict) -> None:
    fresh(state)
    nw = W.network("batch-net", PROD, [W.subnet("batch-subnet", "10.20.0.0/24", gateway=None, pools=[("10.20.0.10", "10.20.0.12")])])
    state["networks"].append(nw)
    state["routers"].append({"id": W.uuid(), "name": "batch-router", "project": PROD, "status": "ACTIVE", "external_network": "public",
                             "admin_state": True, "ha": False, "distributed": False,
                             "interfaces": [{"subnet": "batch-subnet", "ip": "10.20.0.1"}], "routes": []})
    for n, ip in ((1, "10.20.0.10"), (2, "10.20.0.11"), (3, "10.20.0.12")):
        W.add_instance(state, f"batch-0{n}", "m1.small", "ubuntu-22.04", "batch-net", project=PROD, host="compute-02", ip=ip)
    remember_ids(state, ["batch-01", "batch-02", "batch-03"])
    state["lab_facts"]["ips"] = {"batch-01": "10.20.0.10", "batch-02": "10.20.0.11", "batch-03": "10.20.0.12"}
    W.refresh(state)


def _bsub(s: dict) -> dict:
    return next((x for n in s["networks"] for x in n["subnets"] if x["name"] == "batch-subnet"), {})


def _pool_ok(s: dict) -> tuple[bool, str]:
    sub = _bsub(s)
    return need(W.pool_size(sub) >= 20, f"the allocation pool has only {W.pool_size(sub)} addresses; new workers need at least 20")


register(
    "os-neutron-subnet-gateway-dhcp-pool",
    title="batch-net: no default route and the DHCP pool is exhausted",
    ticket="Workers on batch-net have no default gateway and a new worker cannot get an address ('no more IP addresses "
           "available'). The batch-router interface is 10.20.0.1. Fix the subnet so it hands out the correct gateway "
           "and at least 20 addresses, launch worker batch-04 (m1.small, ubuntu-22.04, batch-net), and make the "
           "existing batch-01 pick up the gateway. Do not change the CIDR or disturb the existing workers' addresses.",
    setup=_s_subnet,
    tasks=[
        ("gateway", "batch-subnet advertises gateway 10.20.0.1 (the router's interface address)", "`openstack subnet show batch-subnet` has gateway None. `openstack subnet set --gateway 10.20.0.1 batch-subnet`.",
         lambda s: need(_bsub(s).get("gateway") == "10.20.0.1", f"gateway is {_bsub(s).get('gateway')}, but the router interface is 10.20.0.1")),
        ("pool", "The allocation pool offers at least 20 addresses without the gateway", "The pool is 3 addresses (.10-.12). Replace it: `openstack subnet set --no-allocation-pool --allocation-pool start=10.20.0.10,end=10.20.0.100 batch-subnet`.",
         _pool_ok),
        ("launch", "batch-04 is ACTIVE with an address from the pool and the gateway", "Launch it on batch-net after fixing the pool and gateway.",
         lambda s: need(inst(s, "batch-04").get("status") == "ACTIVE" and inst(s, "batch-04").get("gateway") == "10.20.0.1" and inst(s, "batch-04").get("network") == "batch-net",
                        "batch-04 is not ACTIVE on batch-net with gateway 10.20.0.1 — " + (
                            (inst(s, "batch-04").get("fault") or {}).get("message", "not launched yet") if inst(s, "batch-04") else "not launched yet"))),
        ("renew", "batch-01 has renewed its DHCP lease and now has the gateway", "A running guest only learns a new gateway when its lease renews: reboot batch-01 (`openstack server reboot batch-01`).",
         lambda s: need(inst(s, "batch-01").get("gateway") == "10.20.0.1" and inst(s, "batch-01").get("status") == "ACTIVE", "batch-01 still has no default gateway (it needs a lease renewal)")),
    ],
    constraints=[
        lambda s: need(_bsub(s).get("cidr") == "10.20.0.0/24" and _bsub(s).get("enable_dhcp") is True, "the subnet CIDR or DHCP setting was changed"),
        lambda s: need(all(inst(s, n).get("id") == fact(s, "ids").get(n) and inst(s, n).get("private_ip") == ip for n, ip in fact(s, "ips").items()),
                       "an existing worker was deleted or its address changed"),
    ],
    limitations=[LIM, "A guest picks up the gateway from DHCP at boot or lease renewal; a reboot stands in for the renewal."],
)


# ── 7. compute service disabled + flavor too big ────────────────────────────

def _s_compute(state: dict) -> None:
    fresh(state)
    for h, ram in (("compute-01", 20), ("compute-02", 12), ("compute-03", 12)):
        host(state, h)["ram_gb"] = ram
    state["instances"] = []
    W.add_instance(state, "web-01", "m1.medium", "ubuntu-22.04", "private", project=PROD, host="compute-01", sgs=["web"])
    W.add_instance(state, "cache-01", "m1.xlarge", "ubuntu-22.04", "private", project=PROD, host="compute-01")
    host(state, "compute-02").update(status="disabled", disabled_reason="kernel patching CHG-4417 (completed 2026-10-14)")
    host(state, "compute-03").update(status="disabled", disabled_reason="hardware RMA CHG-4502 (still open)")
    bad = W.add_instance(state, "report-01", "m1.xlarge", "ubuntu-22.04", "private", project=PROD, host="", status="ERROR")
    bad.update(host="", private_ip="", subnet="", fault={"code": 500, "message": "No valid host was found. There are not enough hosts available.", "created": W.now_iso()})
    remember_ids(state, ["web-01", "cache-01"])
    W.refresh(state)


register(
    "os-nova-compute-disabled-no-valid-host",
    title="report-01 stuck in ERROR: 'No valid host was found'",
    ticket="The reporting server report-01 needs 8 GiB RAM and 4 vCPUs. Its launch ended in ERROR with 'No valid host was "
           "found'. compute-01 is full, compute-02's nova-compute was left disabled after patching change CHG-4417 "
           "(finished), compute-03 is disabled for an open hardware RMA (CHG-4502) and must stay disabled. Get "
           "report-01 running on a flavor that actually fits.",
    setup=_s_compute,
    tasks=[
        ("enable", "nova-compute on compute-02 is enabled and up", "`openstack compute service list` shows the Disabled Reason; `openstack compute service set --enable compute-02 nova-compute`.",
         lambda s: need(host(s, "compute-02").get("status") == "enabled" and host(s, "compute-02").get("state") == "up", "nova-compute on compute-02 is still disabled")),
        ("cleanup", "The failed report-01 (ERROR) is deleted", "An ERROR instance is terminal (and still counts against quota): `openstack server delete report-01`.",
         lambda s: need(not [i for i in insts(s, "report-01") if i["status"] == "ERROR"], "report-01 is still in ERROR")),
        ("launch", "report-01 is ACTIVE on a flavor with at least 8 GiB RAM that fits a host", "m1.xlarge (16 GiB) fits no host with 12 GiB RAM: use `openstack hypervisor list`, then launch with m1.large.",
         lambda s: need(inst(s, "report-01").get("status") == "ACTIVE" and (W.flavor_of(s, inst(s, "report-01")["flavor"]) or {}).get("ram_gb", 0) >= 8
                        and host(s, inst(s, "report-01").get("host", "")).get("status") == "enabled", "report-01 is not ACTIVE with at least 8 GiB RAM on an enabled host")),
    ],
    constraints=[
        lambda s: need(host(s, "compute-03").get("status") == "disabled", "compute-03 was re-enabled although its RMA change CHG-4502 is still open"),
        untouched(["web-01", "cache-01"]),
    ],
    limitations=[LIM, "The scheduler filters on enabled+up services and free RAM/vCPU only (no aggregates, affinity, or Placement)."],
)


# ── 8. drain a compute host with live migration ─────────────────────────────

def _s_drain(state: dict) -> None:
    fresh(state)
    host(state, "compute-01").update(ram_gb=64)
    host(state, "compute-02").update(ram_gb=24)
    host(state, "compute-03").update(ram_gb=32)
    state["instances"] = []
    for n, fl in (("web-01", "m1.medium"), ("web-02", "m1.medium"), ("cache-01", "m1.xlarge")):
        W.add_instance(state, n, fl, "ubuntu-22.04", "private", project=PROD, host="compute-01", sgs=["web"])
    W.add_instance(state, "batch-01", "m1.large", "ubuntu-22.04", "private", project=PROD, host="compute-02")
    remember_ids(state, ["web-01", "web-02", "cache-01", "batch-01"])
    W.refresh(state)


_DRAINED = ["web-01", "web-02", "cache-01"]

register(
    "os-drain-compute-live-migrate",
    title="Drain compute-01 for maintenance without downtime",
    ticket="compute-01 goes down for firmware work. Stop new instances landing on it (with a recorded reason), move "
           "web-01, web-02 and cache-01 off it with live migration and NO downtime (no stop, reboot or rebuild), then "
           "launch canary-01 (m1.small, ubuntu-22.04, private) to prove new work goes elsewhere. compute-02 has 16 GiB "
           "free, compute-03 has 32 GiB free: check capacity before choosing destinations.",
    setup=_s_drain,
    tasks=[
        ("disable", "nova-compute on compute-01 is disabled with a reason", "`openstack compute service set --disable --disable-reason \"firmware CHG-5001\" compute-01 nova-compute`.",
         lambda s: need(host(s, "compute-01").get("status") == "disabled" and len(host(s, "compute-01").get("disabled_reason", "").strip()) >= 5,
                        "compute-01 is not disabled with a reason, so the scheduler can still place instances there")),
        ("migrate", "web-01, web-02 and cache-01 run on other hosts and are ACTIVE", "`openstack hypervisor list` for free RAM, then `openstack server migrate --live-migration --host <dest> <server>`. cache-01 (16 GiB) only fits where 16 GiB are free.",
         lambda s: need(all(inst(s, n).get("host") not in ("compute-01", "", None) and inst(s, n).get("status") == "ACTIVE" for n in _DRAINED),
                        "still on compute-01: " + ", ".join(n for n in _DRAINED if inst(s, n).get("host") == "compute-01"))),
        ("canary", "canary-01 is ACTIVE on a host other than compute-01 while compute-01 is drained", "Launch canary-01 after disabling compute-01; check its host with `openstack server show`.",
         lambda s: need(inst(s, "canary-01").get("status") == "ACTIVE" and inst(s, "canary-01").get("host") not in ("compute-01", "")
                        and host(s, "compute-01").get("status") == "disabled", "canary-01 is not ACTIVE on another host while compute-01 is disabled")),
    ],
    constraints=[
        lambda s: need(all(inst(s, n).get("id") == fact(s, "ids")[n] and inst(s, n).get("power_cycles") == 0 for n in _DRAINED + ["batch-01"]),
                       "an instance was stopped, rebooted, rebuilt or deleted — the drain had to be downtime-free"),
        lambda s: need(all(host(s, h).get("status") == "enabled" for h in ("compute-02", "compute-03")), "a destination host was disabled"),
    ],
    limitations=[LIM, "Live migration is instantaneous in the model and only checks destination status and free RAM/vCPU; cold migration is not modelled."],
)


# ── 9. keystone role ────────────────────────────────────────────────────────

def _s_keystone(state: dict) -> None:
    fresh(state)
    nw = project_basics(state, "payments", "payments-net", "10.50.0.0/24")
    project_basics(state, "analytics", "analytics-net", "10.60.0.0/24")
    W.add_instance(state, "payments-api-01", "m1.medium", "ubuntu-22.04", "payments-net", project="payments", host="compute-01",
                   created_by="deploy-bot")
    state["role_assignments"] += [{"user": "deploy-bot", "project": "payments", "role": "reader"},
                                  {"user": "deploy-bot", "project": "analytics", "role": "member"}]
    remember_ids(state, ["payments-api-01"], "payments")
    state["lab_facts"]["alice"] = {"user": "alice", "project": "analytics", "role": "member"}
    W.refresh(state)
    del nw


def _deploy_roles(s: dict, project: str) -> set[str]:
    return W._roles(s, "deploy-bot", project)


register(
    "os-keystone-role-deploy-bot",
    title="CI user deploy-bot gets 403 creating servers in payments",
    ticket="The CI user deploy-bot must launch payments-api-02 (m1.medium, ubuntu-22.04, network payments-net) in the "
           "payments project but gets 'Policy doesn't allow os_compute_api:servers:create to be performed'. Audit also "
           "found deploy-bot holds a role on the analytics project it must not have. Give it the least privilege that "
           "works (no admin), remove the stray analytics access, and prove it by launching the server AS deploy-bot "
           "(`--os-username deploy-bot --os-project-name payments`).",
    setup=_s_keystone,
    tasks=[
        ("member", "deploy-bot has the member role on payments", "`openstack role assignment list --user deploy-bot --names` shows only `reader` on payments. `openstack role add --user deploy-bot --project payments member`.",
         lambda s: need("member" in _deploy_roles(s, "payments"), "deploy-bot has only " + (", ".join(sorted(_deploy_roles(s, "payments"))) or "no role") + " on payments")),
        ("launch", "payments-api-02 was launched by deploy-bot and is ACTIVE", "Run the launch as deploy-bot: `openstack --os-username deploy-bot --os-project-name payments server create ...`.",
         lambda s: need(inst(s, "payments-api-02", "payments").get("status") == "ACTIVE" and inst(s, "payments-api-02", "payments").get("created_by") == "deploy-bot"
                        and inst(s, "payments-api-02", "payments").get("network") == "payments-net",
                        "payments-api-02 does not exist ACTIVE on payments-net, launched by deploy-bot")),
        ("revoke", "deploy-bot has no access to analytics any more", "`openstack role remove --user deploy-bot --project analytics member`.",
         lambda s: need(not _deploy_roles(s, "analytics"), "deploy-bot still holds " + ", ".join(sorted(_deploy_roles(s, "analytics"))) + " on analytics")),
    ],
    constraints=[
        lambda s: need(not any(a["user"] == "deploy-bot" and a["role"] == "admin" for a in s["role_assignments"]), "deploy-bot was made an admin — least privilege is required"),
        lambda s: need(fact(s, "alice") in s["role_assignments"], "alice's assignment on analytics was removed"),
        untouched(["payments-api-01"], "payments"),
    ],
    limitations=[LIM, "Policy is reduced to: reader = read only, member/admin = write. Passwords and token expiry are not modelled."],
)


# ── 10. glance sharing ──────────────────────────────────────────────────────

IMG = "golden-ubuntu-22.04-hardened"


def _s_glance(state: dict) -> None:
    fresh(state)
    project_basics(state, "platform", "platform-net", "10.70.0.0/24")
    project_basics(state, "analytics", "analytics-net", "10.60.0.0/24")
    state["images"].append({"id": W.uuid(), "name": IMG, "status": "active", "size_gb": 9, "visibility": "private", "owner": "platform",
                            "min_disk": 10, "min_ram": 512, "members": [], "disk_format": "qcow2"})
    W.add_instance(state, "platform-ci-01", "m1.medium", IMG, "platform-net", project="platform", host="compute-01")
    remember_ids(state, ["platform-ci-01"], "platform")
    W.refresh(state)


def _golden(s: dict) -> dict:
    return next((i for i in s["images"] if i["name"] == IMG), {})


def _member(s: dict) -> dict:
    return next((m for m in _golden(s).get("members", []) if m["project"] == "analytics"), {})


register(
    "os-glance-share-private-image",
    title="analytics cannot launch from the platform team's hardened image",
    ticket="alice (project analytics) must launch notebook-01 from the hardened image golden-ubuntu-22.04-hardened owned by "
           "the platform project. She gets 'Image could not be found'. The image must only be shared with analytics: it "
           "must NOT be made public or community. Use Glance's sharing workflow, then launch notebook-01 (m1.small, "
           "network analytics-net) in analytics.",
    setup=_s_glance,
    tasks=[
        ("share", "The image is shared with the analytics project", "Only `shared` images have members: `openstack image set --shared <image>` then `openstack image add project <image> analytics` (as the platform project).",
         lambda s: need(_golden(s).get("visibility") == "shared" and bool(_member(s)), "the image is not shared with analytics (visibility must be shared and analytics a member)")),
        ("accept", "analytics has accepted the membership", "The consumer accepts: `openstack --os-username alice --os-project-name analytics image set --accept <image>`.",
         lambda s: need(_member(s).get("status") == "accepted", "the membership of analytics is " + (_member(s).get("status") or "missing") + ", not accepted")),
        ("launch", "notebook-01 is ACTIVE in analytics from that image", "Launch it in the analytics project once the membership is accepted.",
         lambda s: need(inst(s, "notebook-01", "analytics").get("status") == "ACTIVE" and inst(s, "notebook-01", "analytics").get("image") == IMG,
                        "notebook-01 does not exist ACTIVE in analytics from the hardened image")),
    ],
    constraints=[
        lambda s: need(_golden(s).get("visibility") in ("shared", "private") and _golden(s).get("owner") == "platform", "the image was made public/community or its owner changed"),
        untouched(["platform-ci-01"], "platform"),
    ],
    limitations=[LIM, "Image data upload and checksums are not modelled; only the Glance v2 visibility and membership rules."],
)


# ── 11. heat stack failure ──────────────────────────────────────────────────

def _s_heat(state: dict) -> None:
    fresh(state)
    ctx = {"user": "admin", "project": PROD, "admin": True}
    good = {"id": W.uuid(), "name": "db-tier", "project": PROD, "status": "", "reason": "", "created": W.now_iso(), "updated": W.now_iso(),
            "parameters": {"image": "ubuntu-22.04", "flavor": "m1.medium", "network": "private", "key_name": "lab-key"}, "resources": [], "server": ""}
    state["heat_stacks"].append(good)
    W._stack_apply(state, ctx, good, "CREATE")
    srv = by_id(state, good["server"])
    srv.pop("_transition", None)
    srv.update(status="ACTIVE", power_state="Running")
    bad = {"id": W.uuid(), "name": "web-tier-v2", "project": PROD, "status": "", "reason": "", "created": W.now_iso(), "updated": W.now_iso(),
           "parameters": {"image": "ubuntu-22.04", "flavor": "m1.medum", "network": "private", "key_name": "lab-keyy"}, "resources": [], "server": ""}
    state["heat_stacks"].append(bad)
    W._stack_apply(state, ctx, bad, "CREATE")
    state["lab_facts"]["db_server"] = good["server"]
    remember_ids(state, ["web-01"])
    W.refresh(state)


def _tier(s: dict) -> dict:
    return next((x for x in s["heat_stacks"] if x["name"] == "web-tier-v2"), {})


register(
    "os-heat-stack-create-failed",
    title="Heat stack web-tier-v2 is CREATE_FAILED",
    ticket="The orchestration stack web-tier-v2 never came up (CREATE_FAILED). Find the cause with Heat's failure listing, "
           "fix the stack's inputs and get it to a complete state with its server ACTIVE. There may be more than one "
           "problem. Do not touch the healthy db-tier stack.",
    setup=_s_heat,
    tasks=[
        ("flavor", "The stack's flavor parameter names a real flavor", "`openstack stack failures list web-tier-v2` names the flavor Nova could not find; compare with `openstack flavor list`.",
         lambda s: need(bool(_tier(s)) and _tier(s)["parameters"].get("flavor") in [f["name"] for f in s["flavors"]],
                        "the stack's flavor parameter does not exist: " + str(_tier(s).get("parameters", {}).get("flavor")))),
        ("keypair", "The stack's key_name parameter names a keypair that exists", "After the first fix a second failure appears: `openstack keypair list` vs the key_name parameter.",
         lambda s: need(bool(_tier(s)) and _tier(s)["parameters"].get("key_name") in [k["name"] for k in s["keypairs"]],
                        "the key_name parameter names no existing keypair: " + str(_tier(s).get("parameters", {}).get("key_name")))),
        ("complete", "web-tier-v2 is CREATE_COMPLETE or UPDATE_COMPLETE with its server ACTIVE", "`openstack stack update --existing --parameter flavor=m1.medium --parameter key_name=lab-key web-tier-v2` (or delete and recreate it).",
         lambda s: need(_tier(s).get("status") in ("CREATE_COMPLETE", "UPDATE_COMPLETE") and by_id(s, _tier(s).get("server", "")).get("status") == "ACTIVE",
                        "stack is " + str(_tier(s).get("status")) + ": " + str(_tier(s).get("reason", "")))),
    ],
    constraints=[
        lambda s: need(any(x["name"] == "db-tier" for x in s["heat_stacks"]) and bool(by_id(s, fact(s, "db_server"))), "the healthy db-tier stack or its server was removed"),
        untouched(["web-01"]),
    ],
    limitations=[LIM, "A stack is one OS::Nova::Server; templates are not parsed, only the parameters (image, flavor, network, key_name) are validated against the cloud."],
)


# ── rebuilt hand-made labs ──────────────────────────────────────────────────

def _s_attach(state: dict) -> None:
    fresh(state)
    W.add_volume(state, "vol-web-data", 50, project=PROD)
    state["lab_facts"]["vol_id"] = state["volumes"][-1]["id"]
    remember_ids(state, ["web-01"])
    W.refresh(state)


def _wd(s: dict) -> dict:
    return next((v for v in s["volumes"] if v["id"] == fact(s, "vol_id")), {})


register(
    "openstack-attach-cinder-volume",
    title="Attach the pending Cinder volume before the import job runs",
    ticket="vol-web-data (50 GiB) was created for tonight's import job on web-01 but never attached. Attach it to web-01 at "
           "/dev/vdb, the device the job expects. web-01 must stay up and the volume must not be recreated.",
    setup=_s_attach,
    tasks=[
        ("attached", "vol-web-data is attached to web-01", "Attach from Horizon (Volumes > Attach) or `openstack server add volume web-01 vol-web-data`.",
         lambda s: need(_wd(s).get("attached_to") == inst(s, "web-01").get("id") and _wd(s).get("status") == "in-use", "vol-web-data is not attached to web-01")),
        ("device", "The attachment is at /dev/vdb and web-01 is ACTIVE", "Use --device /dev/vdb (the default for the first extra disk).",
         lambda s: need(_wd(s).get("device") == "/dev/vdb" and inst(s, "web-01").get("status") == "ACTIVE", "the device is " + str(_wd(s).get("device")) + ", not /dev/vdb")),
    ],
    constraints=[lambda s: need(bool(_wd(s)), "vol-web-data was deleted"), untouched(["web-01"])],
    limitations=[LIM, "Confirming the disk with lsblk in the Linux lab terminal is a separate, ungraded step."],
)


def _s_launch(state: dict) -> None:
    fresh(state)
    add_fip(state, "172.24.4.100")
    remember_ids(state, ["web-01"])
    W.refresh(state)


register(
    "openstack-launch-web-instance",
    title="Launch a web instance and publish it",
    ticket="Launch app-02 (ubuntu-22.04, m1.small, network private) as a web server: it must use the web security group and "
           "the lab-key keypair, and be published on the pre-allocated floating IP 172.24.4.100 so https from outside "
           "reaches it.",
    setup=_s_launch,
    tasks=[
        ("launch", "app-02 is ACTIVE (ubuntu-22.04, m1.small, private)", "Launch Instance in Horizon or `openstack server create --flavor m1.small --image ubuntu-22.04 --network private app-02`.",
         lambda s: need(inst(s, "app-02").get("status") == "ACTIVE" and inst(s, "app-02").get("flavor") == "m1.small" and inst(s, "app-02").get("image") == "ubuntu-22.04"
                        and inst(s, "app-02").get("network") == "private", "app-02 is not ACTIVE with flavor m1.small, image ubuntu-22.04 on private")),
        ("hardening", "app-02 uses security group web and keypair lab-key", "Add `--security-group web --key-name lab-key` at launch (a security group cannot be swapped in this model after launch: delete and relaunch).",
         lambda s: need("web" in inst(s, "app-02").get("security_groups", []) and inst(s, "app-02").get("key_name") == "lab-key", "app-02 lacks security group web or key lab-key")),
        ("published", "https from outside reaches app-02 on 172.24.4.100", "`openstack server add floating ip app-02 172.24.4.100`, then `curl https://172.24.4.100/` from the bastion.",
         lambda s: (lambda r: need(r[0] and good_probe(s, "172.24.4.100", "tcp", 443) and inst(s, "app-02").get("floating_ip") == "172.24.4.100",
                                   r[1] if not r[0] else "associate the floating IP and prove it with curl from the bastion"))(
             W.reach(s, W.BASTION_IP, "172.24.4.100", "tcp", 443))),
    ],
    constraints=[untouched(["web-01"])],
    limitations=[LIM],
)
