"""`openstack` CLI (python-openstackclient 6.6, release 2024.1) over the graded OpenStack world.

Every write goes through the engine's `apply_action` (the same code path as the Horizon forms), every read renders
from state, so the shell and the dashboard cannot disagree. Names follow the official reference
(docs.openstack.org/python-openstackclient/2024.1). Anything not modelled is a loud non-zero error, never a no-op.
Bastion tools `ping`, `ssh` and `curl` run from the management host 203.0.113.10 outside the cloud.
"""

from __future__ import annotations

import shlex
from typing import Callable

from . import openstack_world as W

BOOL_FLAGS = {
    "live_migration", "force", "hard", "all_projects", "enable", "disable", "accept", "reject", "pending", "public",
    "private", "shared", "community", "egress", "ingress", "existing", "yes", "wait", "long", "dhcp", "no_dhcp",
    "no_allocation_pool", "no_external_gateway", "y",
}
REPEAT = {"property", "parameter", "security_group", "allocation_pool", "c", "column"}
Do = Callable[[str, dict], dict]


def _fail(msg: str, rc: int = 1) -> dict:
    return {"ok": False, "rc": rc, "error": msg, "stdout": "", "stderr": msg}


def _out(text: str, message: str = "") -> dict:
    return {"ok": True, "rc": 0, "stdout": text, "stderr": "", "message": message or text}


def table(headers: list[str], rows: list[list]) -> str:
    widths = [len(h) for h in headers]
    for r in rows:
        for i, c in enumerate(r):
            widths[i] = max(widths[i], len(str(c)))
    sep = "+" + "+".join("-" * (w + 2) for w in widths) + "+"
    lines = [sep, "| " + " | ".join(h.ljust(widths[i]) for i, h in enumerate(headers)) + " |", sep]
    lines += ["| " + " | ".join(str(c).ljust(widths[i]) for i, c in enumerate(r)) + " |" for r in rows]
    return "\n".join(lines + [sep])


def parse(tokens: list[str]) -> tuple[list[str], dict]:
    pos, opts, i = [], {}, 0
    while i < len(tokens):
        t = tokens[i]
        if t.startswith("-") and len(t) > 1:
            raw = t.lstrip("-")
            val: str | None = None
            if "=" in raw:
                raw, val = raw.split("=", 1)
            key = raw.replace("-", "_")
            if val is None:
                if key in BOOL_FLAGS or i + 1 >= len(tokens) or (tokens[i + 1].startswith("--")):
                    val = "true"
                else:
                    val = tokens[i + 1]
                    i += 1
            if key in REPEAT:
                opts.setdefault(key, []).append(val)
            else:
                opts[key] = val
        else:
            pos.append(t)
        i += 1
    return pos, opts


def _scoped(state: dict, items: list[dict], ctx: dict, opts: dict, key: str = "project") -> list[dict]:
    if ctx["admin"] and opts.get("all_projects"):
        return items
    return [i for i in items if i.get(key) == ctx["project"]]


def _kv(d: dict, skip: tuple = ()) -> str:
    return table(["Field", "Value"], [[k, v] for k, v in d.items() if not k.startswith("_") and k not in skip])


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _format(res: dict, o: dict) -> dict:
    """Honour `-c COLUMN` and `-f table|value|json|csv` on the tables this CLI prints (python-openstackclient does)."""
    fmt = (o.get("f") or o.get("format") or "table").lower()
    cols = [c.lower() for c in (o.get("c", []) + o.get("column", []))]
    if not res.get("ok") or res.get("stdout", "").count("\n") < 3 or (fmt == "table" and not cols):
        return res
    if fmt not in ("table", "value", "json", "csv"):
        return _fail(f"openstack: output format '{fmt}' is not modelled (use table, value, json or csv)", 2)
    rows = [_cells(ln) for ln in res["stdout"].splitlines() if ln.startswith("|")]
    if not rows:
        return res
    head, body = rows[0], rows[1:]
    if head == ["Field", "Value"]:
        data = [{h: v for h, v in body}]
        names = [r[0] for r in body]
        head_out = [n for n in names if not cols or n.lower() in cols]
        records = [{n: data[0][n] for n in head_out}]
    else:
        head_out = [h for h in head if not cols or h.lower() in cols]
        records = [{h: r[i] for i, h in enumerate(head) if h in head_out} for r in body]
    unknown = [c for c in cols if c not in [h.lower() for h in head_out]]
    if unknown:
        return _fail(f"openstack: no column named {unknown[0]!r} in this output", 2)
    if fmt == "json":
        import json as _json
        out = _json.dumps(records[0] if head == ["Field", "Value"] else records, indent=2)
    elif fmt == "value":
        out = "\n".join(" ".join(str(r[h]) for h in head_out) for r in records) if head != ["Field", "Value"] else "\n".join(str(records[0][h]) for h in head_out)
    elif fmt == "csv":
        out = "\n".join([",".join(f'"{h}"' for h in head_out)] + [",".join(f'"{r[h]}"' for h in head_out) for r in records])
    else:
        out = table(["Field", "Value"], [[h, records[0][h]] for h in head_out]) if head == ["Field", "Value"] else table(head_out, [[r[h] for h in head_out] for r in records])
    return {**res, "stdout": out, "message": out}


def run(state: dict, tokens: list[str], do_raw: Do) -> dict:
    pos, opts = parse(tokens)
    out = _run(state, tokens, do_raw)
    return _format(out, opts) if pos else out


def _run(state: dict, tokens: list[str], do_raw: Do) -> dict:
    pos, opts = parse(tokens)
    if not pos:
        return _fail("openstack: no command given. Try 'openstack help'.", 2)
    ctx = W.ctx_of(state, {"as_user": opts.get("os_username"), "as_project": opts.get("os_project_name")})

    def do(action: str, payload: dict) -> dict:
        res = do_raw(action, {**payload, "as_user": ctx["user"], "as_project": ctx["project"]})
        if res.get("ok"):
            return _out(res.get("message") or "OK")
        return _fail(res.get("error") or "failed")

    e = W.authz(state, ctx, write=False)
    if e:
        return _fail(e["error"])
    head = " ".join(pos[:2])
    obj, args = pos[0], pos[1:]
    handlers = {
        "server": _server, "volume": _volume, "network": _network, "subnet": _subnet, "router": _router,
        "security": _security, "floating": _floating, "image": _image, "flavor": _flavor, "quota": _quota,
        "compute": _compute, "hypervisor": _hypervisor, "user": _user, "role": _role, "project": _project,
        "stack": _stack, "keypair": _keypair,
    }
    fn = handlers.get(obj)
    if not fn:
        return _fail(f"openstack: '{head}' is not an openstack command. See 'openstack help'.", 2)
    return fn(state, ctx, args, opts, do)


def bastion(state: dict, tokens: list[str], do_raw: Do) -> dict:
    """ping / ssh / curl from the management host outside the cloud."""
    pos, opts = parse(tokens[1:])
    cmd = tokens[0]
    target = next((p for p in pos if p and p[0].isdigit() or "@" in p), "")
    target = target.split("@")[-1].split(":")[0]
    port = opts.get("p") or opts.get("port")
    proto, p = ("icmp", None) if cmd == "ping" else ("tcp", 22)
    if cmd == "curl":
        url = next((x for x in pos if x.startswith("http")), target)
        https = url.startswith("https")
        host = url.split("://")[-1].split("/")[0]
        target, _, hp = host.partition(":")
        p = int(hp) if hp else (443 if https else 80)
    elif port:
        p = int(port)
    if not target:
        return _fail(f"{cmd}: no target given", 2)
    res = do_raw("probe", {"target": target, "protocol": proto, "port": p})
    good = bool(res.get("reachable"))
    if cmd == "ping":
        text = (f"PING {target}: 64 bytes from {target}: icmp_seq=1 ttl=62\n--- 1 packets transmitted, 1 received, 0% packet loss"
                if good else f"PING {target}: Request timeout\n--- 1 packets transmitted, 0 received, 100% packet loss")
    elif cmd == "ssh":
        text = (f"Welcome to {target}\n(connected on port {p})" if good else
                f"ssh: connect to host {target} port {p}: Connection timed out")
    else:
        text = "HTTP/1.1 200 OK" if good else f"curl: (28) Failed to connect to {target} port {p}: Connection timed out"
    note = f"\n[simulator: {res.get('message')}]" if not good else ""
    return {"ok": good, "rc": 0 if good else (255 if cmd == "ssh" else 1), "stdout": text, "stderr": "" if good else note.strip(),
            "message": text + note, "error": "" if good else text}


# ── objects ─────────────────────────────────────────────────────────────────

def _server(state, ctx, args, o, do):
    verb, rest = (args[0] if args else ""), args[1:]
    if verb == "list":
        rows = [[i["id"], i["name"], i["status"], f"{i['network']}={i['private_ip']}" + (f", {i['floating_ip']}" if i.get("floating_ip") else ""),
                 i["image"], i["flavor"]] for i in _scoped(state, state["instances"], ctx, o)]
        return _out(table(["ID", "Name", "Status", "Networks", "Image", "Flavor"], rows))
    if verb == "show":
        inst = W._inst(state, {"instance": rest[0] if rest else ""}, ctx)
        if not inst:
            return _fail(f"No server with a name or ID of '{rest[0] if rest else ''}' exists.")
        d = {k: v for k, v in inst.items() if k not in ("fault", "gateway") and not k.startswith("_")}
        d["OS-EXT-SRV-ATTR:host"] = d.pop("host", "")
        d["project_id"] = d.pop("project", "")
        if inst.get("fault"):
            d["fault"] = f"{{'code': {inst['fault']['code']}, 'message': '{inst['fault']['message']}'}}"
        d["addresses"] = f"{inst['network']}={inst['private_ip']}"
        d["default_gateway"] = inst.get("gateway") or "(none from DHCP)"
        return _out(_kv(d))
    if verb == "create":
        if not rest:
            return _fail("openstack server create: a server name is required", 2)
        sgs = []
        for g in o.get("security_group", []):
            sgs += g.split(",")
        return do("create_instance", {"name": rest[0], "flavor": o.get("flavor"), "image": o.get("image"),
                                      "network": o.get("network") or o.get("nic") or "private",
                                      "security_groups": sgs or None, "key_name": o.get("key_name")})
    if verb in ("delete", "start", "stop", "reboot"):
        if not rest:
            return _fail(f"openstack server {verb}: a server name or ID is required", 2)
        return do(f"{verb}_instance" if verb != "delete" else "delete_instance", {"instance": rest[0]})
    if verb == "resize":
        if not rest or not o.get("flavor"):
            return _fail("openstack server resize: <server> and --flavor are required", 2)
        return do("resize_instance", {"instance": rest[0], "flavor": o["flavor"]})
    if verb == "set":
        if o.get("state"):
            return _fail("Refused: `server set --state` only rewrites the database record (reset-state). "
                         "This lab is graded on the real state: fix the cause and relaunch.")
        return _fail("openstack server set: only --state exists in this simulator, and it is refused in graded labs", 2)
    if verb == "migrate":
        if not o.get("live_migration"):
            return _fail("openstack server migrate: cold migration (resize + confirm) is not modelled; use --live-migration", 2)
        if not rest:
            return _fail("openstack server migrate: a server is required", 2)
        return do("live_migrate", {"instance": rest[0], "host": o.get("host")})
    if verb in ("add", "remove") and rest:
        kind, ops = rest[0], rest[1:]
        if kind == "volume" and len(ops) >= 2:
            if verb == "add":
                return do("attach_volume", {"instance": ops[0], "volume": ops[1], "device": o.get("device")})
            return do("detach_volume", {"volume": ops[1]})
        if kind == "security" and ops and ops[0] == "group" and len(ops) >= 3:
            return do("add_server_sg" if verb == "add" else "remove_server_sg", {"instance": ops[1], "security_group": ops[2]})
        if kind == "floating" and ops and ops[0] == "ip" and len(ops) >= 3:
            return do("associate_floating_ip" if verb == "add" else "disassociate_floating_ip",
                      {"instance": ops[1], "address": ops[2]})
    return _fail(f"openstack server: '{verb}' is not a recognized subcommand.", 2)


def _volume(state, ctx, args, o, do):
    verb, rest = (args[0] if args else ""), args[1:]
    if verb == "snapshot":
        sverb, srest = (rest[0] if rest else ""), rest[1:]
        if sverb == "list":
            rows = [[s["id"], s["name"], s["volume"], s["size_gb"], s["status"], s["created"]]
                    for s in _scoped(state, state["volume_snapshots"], ctx, o)]
            return _out(table(["ID", "Name", "Volume", "Size", "Status", "Created At"], rows))
        if sverb == "create" and srest:
            return do("create_volume_snapshot", {"snapshot_name": srest[0], "volume": o.get("volume"), "force": o.get("force")})
        if sverb == "delete" and srest:
            return do("delete_volume_snapshot", {"snapshot": srest[0]})
        return _fail("openstack volume snapshot: use list | create --volume V [--force] NAME | delete NAME", 2)
    if verb == "list":
        names = {i["id"]: i["name"] for i in state["instances"]}
        rows = [[v["id"], v["name"], v["status"], v["size_gb"],
                 f"Attached to {names.get(v['attached_to'], v['attached_to'])} on {v['device']}" if v.get("attached_to") else ""]
                for v in _scoped(state, state["volumes"], ctx, o)]
        return _out(table(["ID", "Name", "Status", "Size", "Attached to"], rows))
    if verb == "show":
        vol = W._vol(state, rest[0] if rest else "", ctx)
        return _out(_kv(vol)) if vol else _fail(f"No volume with a name or ID of '{rest[0] if rest else ''}' exists.")
    if verb == "create":
        if not rest:
            return _fail("openstack volume create: a name is required", 2)
        return do("create_volume", {"name": rest[0], "size_gb": o.get("size"), "snapshot": o.get("snapshot")})
    if verb == "set":
        if rest and o.get("size"):
            return do("extend_volume", {"volume": rest[0], "size_gb": o["size"]})
        return _fail("openstack volume set: only --size (extend) is modelled", 2)
    if verb == "delete" and rest:
        return do("delete_volume", {"volume": rest[0]})
    return _fail(f"openstack volume: '{verb}' is not a recognized subcommand.", 2)


def _network(state, ctx, args, o, do):
    verb, rest = (args[0] if args else ""), args[1:]
    nets = [n for n in state["networks"] if ctx["admin"] or n["project"] == ctx["project"] or n.get("shared") or n.get("external")]
    if verb == "list":
        return _out(table(["ID", "Name", "Subnets"], [[n["id"], n["name"], ", ".join(s["name"] for s in n["subnets"])] for n in nets]))
    if verb == "show" and rest:
        n = next((x for x in nets if rest[0] in (x["id"], x["name"])), None)
        return _out(_kv({k: v for k, v in n.items() if k != "subnets"})) if n else _fail(f"No network with a name or ID of '{rest[0]}' exists.")
    if verb == "create" and rest:
        return do("create_network", {"name": rest[0]})
    return _fail(f"openstack network: '{verb}' is not a recognized subcommand.", 2)


def _subnet(state, ctx, args, o, do):
    verb, rest = (args[0] if args else ""), args[1:]
    subs = [(n, s) for n in state["networks"] if ctx["admin"] or n["project"] == ctx["project"] or n.get("shared") for s in n["subnets"]]
    if verb == "list":
        return _out(table(["ID", "Name", "Network", "Subnet"], [[s["id"], s["name"], n["name"], s["cidr"]] for n, s in subs]))
    if verb == "show" and rest:
        hit = next(((n, s) for n, s in subs if rest[0] in (s["id"], s["name"])), None)
        if not hit:
            return _fail(f"No subnet with a name or ID of '{rest[0]}' exists.")
        n, s = hit
        d = {"name": s["name"], "network": n["name"], "cidr": s["cidr"], "gateway_ip": s["gateway"] or "None",
             "enable_dhcp": s["enable_dhcp"],
             "allocation_pools": "; ".join(f"{p['start']}-{p['end']}" for p in s["pools"]) or "(none)",
             "pool_size": W.pool_size(s)}
        return _out(_kv(d))
    if verb == "create" and rest:
        if not (o.get("network") and o.get("subnet_range")):
            return _fail("openstack subnet create: --network and --subnet-range are required", 2)
        return do("create_subnet", {"name": rest[0], "network": o["network"], "cidr": o["subnet_range"],
                                    "gateway": o.get("gateway"), "no_dhcp": o.get("no_dhcp")})
    if verb == "set" and rest:
        payload = {"subnet": rest[0]}
        if "gateway" in o:
            payload["gateway"] = o["gateway"]
        if o.get("no_allocation_pool"):
            payload["no_allocation_pool"] = True
        if o.get("allocation_pool"):
            payload["allocation_pool"] = o["allocation_pool"][0]
            extra = o["allocation_pool"][1:]
            if extra:
                payload["pools"] = [dict(kv.split("=", 1) for kv in x.split(",")) for x in extra]
        if o.get("dhcp"):
            payload["dhcp"] = "true"
        if o.get("no_dhcp"):
            payload["dhcp"] = "false"
        if len(payload) == 1:
            return _fail("openstack subnet set: nothing to set (use --gateway, --allocation-pool, --dhcp)", 2)
        return do("set_subnet", payload)
    return _fail(f"openstack subnet: '{verb}' is not a recognized subcommand.", 2)


def _router(state, ctx, args, o, do):
    verb, rest = (args[0] if args else ""), args[1:]
    routers = [r for r in state["routers"] if ctx["admin"] or r.get("project") == ctx["project"]]
    if verb == "list":
        return _out(table(["ID", "Name", "Status", "External gateway"], [[r["id"], r["name"], r["status"], r["external_network"] or "None"] for r in routers]))
    if verb == "show" and rest:
        r = next((x for x in routers if rest[0] in (x["id"], x["name"])), None)
        if not r:
            return _fail(f"No router with a name or ID of '{rest[0]}' exists.")
        return _out(_kv({"name": r["name"], "status": r["status"], "external_gateway_info": r["external_network"] or "None",
                         "interfaces": "; ".join(f"{x['subnet']}@{x['ip']}" for x in r["interfaces"]) or "(none)"}))
    if verb == "create" and rest:
        return do("create_router", {"name": rest[0]})
    if verb == "set" and rest:
        if "enable" in o or "disable" in o:
            return do("set_router", {"router": rest[0], "enable": o.get("enable"), "disable": o.get("disable")})
        if "external_gateway" in o:
            return do("set_router_gateway", {"router": rest[0], "network": o["external_gateway"]})
        return _fail("openstack router set: only --external-gateway and --enable/--disable are modelled", 2)
    if verb == "unset" and rest and o.get("external_gateway"):
        return do("set_router_gateway", {"router": rest[0], "network": ""})
    if verb in ("add", "remove") and len(rest) >= 3 and rest[0] == "subnet":
        return do("add_router_interface" if verb == "add" else "remove_router_interface", {"router": rest[1], "subnet": rest[2]})
    return _fail(f"openstack router: '{verb}' is not a recognized subcommand.", 2)


def _security(state, ctx, args, o, do):
    if not args or args[0] not in ("group",):
        return _fail("openstack security: use 'security group ...'", 2)
    rest = args[1:]
    if rest and rest[0] == "rule":
        verb, ops = (rest[1] if len(rest) > 1 else ""), rest[2:]
        if verb == "list":
            rows = []
            for sg in _scoped(state, state["security_groups"], ctx, o):
                if ops and ops[0] not in (sg["name"], sg["id"]):
                    continue
                for r in sg["rules"]:
                    ports = f"{r['port_min']}:{r['port_max']}" if r.get("port_min") else ""
                    rows.append([r["id"], r["protocol"], r["remote"], ports, r["direction"], sg["name"]])
            return _out(table(["ID", "IP Protocol", "IP Range", "Port Range", "Direction", "Security Group"], rows))
        if verb == "create":
            if not ops:
                return _fail("openstack security group rule create: a group is required", 2)
            return do("add_security_group_rule", {
                "name": ops[0], "direction": "egress" if o.get("egress") else "ingress", "protocol": o.get("protocol") or "tcp",
                "port_min": (o.get("dst_port") or "").split(":")[0], "port_max": (o.get("dst_port") or "").split(":")[-1],
                "remote": o.get("remote_ip") or "0.0.0.0/0"})
        if verb == "delete" and ops:
            return do("delete_security_group_rule", {"rule_id": ops[0]})
        return _fail(f"openstack security group rule: '{verb}' is not recognized.", 2)
    verb, ops = (rest[0] if rest else ""), rest[1:]
    if verb == "list":
        return _out(table(["ID", "Name", "Rules"], [[s["id"], s["name"], len(s["rules"])] for s in _scoped(state, state["security_groups"], ctx, o)]))
    if verb == "show" and ops:
        sg = W._sg(state, ops[0], ctx)
        if not sg:
            return _fail(f"No security group with a name or ID of '{ops[0]}' exists.")
        return _out(_kv({"name": sg["name"], "id": sg["id"], "rules": "; ".join(f"{r['direction']} {r['protocol']} {r['port_min'] or ''}-{r['port_max'] or ''} {r['remote']}" for r in sg["rules"])}))
    if verb == "create" and ops:
        return do("create_security_group", {"name": ops[0]})
    return _fail(f"openstack security group: '{verb}' is not recognized.", 2)


def _floating(state, ctx, args, o, do):
    if not args or args[0] != "ip":
        return _fail("openstack floating: use 'floating ip ...'", 2)
    verb, rest = (args[1] if len(args) > 1 else ""), args[2:]
    names = {i["id"]: i["name"] for i in state["instances"]}
    if verb == "list":
        return _out(table(["ID", "Floating IP Address", "Pool", "Server", "Status"], [
            [f["id"], f["address"], f["pool"], names.get(f["instance"], "-"), f["status"]]
            for f in _scoped(state, state["floating_ips"], ctx, o)]))
    if verb == "create":
        return do("allocate_floating_ip", {"pool": rest[0] if rest else "public"})
    if verb == "show" and rest:
        f = W._fip(state, rest[0], ctx)
        return _out(_kv({"floating_ip_address": f["address"], "floating_network": f["pool"], "status": f["status"],
                         "server": names.get(f["instance"], "None")})) if f else _fail(f"No floating IP found for {rest[0]}")
    if verb == "delete" and rest:
        return do("release_floating_ip", {"address": rest[0]})
    if verb == "set":
        srv = o.get("port") or o.get("server")
        if rest and srv:
            return do("associate_floating_ip", {"address": rest[0], "instance": srv})
        return _fail("openstack floating ip set: <ip> and --port <server> are required", 2)
    return _fail(f"openstack floating ip: '{verb}' is not recognized.", 2)


def _image(state, ctx, args, o, do):
    verb, rest = (args[0] if args else ""), args[1:]
    if verb == "list":
        rows = []
        for im in state["images"]:
            seen = (im["visibility"] in ("public", "community") or im["owner"] == ctx["project"]
                    or any(m["project"] == ctx["project"] and m["status"] == "accepted" for m in im["members"]))
            if seen or (ctx["admin"] and o.get("all_projects")):
                rows.append([im["id"], im["name"], im["status"]])
        return _out(table(["ID", "Name", "Status"], rows))
    if verb == "show" and rest:
        im = W.find_image(state, rest[0], ctx)
        if not im:
            return _fail(f"No image with a name or ID of '{rest[0]}' exists.")
        return _out(_kv({k: v for k, v in im.items() if k not in ("members",)}))
    if verb == "set" and rest:
        for vis in ("public", "private", "shared", "community"):
            if o.get(vis):
                return do("set_image", {"image": rest[0], "visibility": vis})
        for st, flag in (("accepted", "accept"), ("rejected", "reject"), ("pending", "pending")):
            if o.get(flag):
                return do("set_image_member_status", {"image": rest[0], "status": st})
        return _fail("openstack image set: use --public/--private/--shared/--community or --accept/--reject/--pending", 2)
    if verb == "add" and len(rest) >= 3 and rest[0] == "project":
        return do("share_image", {"image": rest[1], "project": rest[2]})
    if verb == "member" and len(rest) >= 2 and rest[0] == "list":
        im = W._image_any(state, rest[1])
        if not im:
            return _fail(f"No image with a name or ID of '{rest[1]}' exists.")
        return _out(table(["Image ID", "Member ID", "Status"], [[im["id"], m["project"], m["status"]] for m in im["members"]]))
    return _fail(f"openstack image: '{verb}' is not a recognized subcommand.", 2)


def _flavor(state, ctx, args, o, do):
    verb, rest = (args[0] if args else ""), args[1:]
    if verb == "list":
        return _out(table(["Name", "RAM (GiB)", "Disk", "VCPUs"], [[f["name"], f["ram_gb"], f["disk_gb"], f["vcpus"]] for f in state["flavors"]]))
    if verb == "show" and rest:
        f = W.flavor_of(state, rest[0])
        if not f:
            return _fail(f"No flavor with a name or ID of '{rest[0]}' exists.")
        props = ", ".join(f"{k}='{v}'" for k, v in (f.get("properties") or {}).items())
        return _out(_kv({"name": f["name"], "vcpus": f["vcpus"], "ram": f["ram_gb"] * 1024, "disk": f["disk_gb"], "properties": props}))
    if verb == "create" and rest:
        ram = str(o.get("ram") or "")
        return do("create_flavor", {"name": rest[-1], "vcpus": o.get("vcpus"), "disk_gb": o.get("disk"),
                                    "ram_gb": int(ram) // 1024 if ram.isdigit() else ram})
    if verb == "delete" and rest:
        return do("delete_flavor", {"name": rest[0]})
    if verb == "set" and rest:
        props = o.get("property")
        props = props if isinstance(props, list) else [props] if props else []
        if not props:
            return _fail("openstack flavor set: --property key=value is required", 2)
        res = None
        for prop in props:
            res = do("set_flavor", {"name": rest[-1], "property": prop})
            if not res.get("ok"):
                break
        return res
    return _fail("openstack flavor: list | show | create --vcpus N --ram MB --disk GB NAME | set --property k=v NAME | delete are modelled", 2)


def _quota(state, ctx, args, o, do):
    verb, rest = (args[0] if args else ""), args[1:]
    proj = rest[0] if rest else ctx["project"]
    if verb == "show":
        q = state["quotas"].get(proj)
        if q is None:
            return _fail(f"No project with a name or ID of '{proj}' exists.")
        use = W.quota_usage(state, proj)
        return _out(table(["Resource", "Limit", "In use"], [[k, v, use.get(k, 0)] for k, v in q.items()]))
    if verb == "set" and rest:
        return do("set_quota", {"project": rest[0], "instances": o.get("instances"), "cores": o.get("cores"),
                                "ram_gb": o.get("ram") and int(o["ram"]) // 1024, "volumes": o.get("volumes"),
                                "gigabytes": o.get("gigabytes"), "floatingips": o.get("floating_ips")})
    return _fail("openstack quota: use 'quota show [PROJECT]' or 'quota set --instances N PROJECT'", 2)


def _compute(state, ctx, args, o, do):
    if args[:2] == ["service", "list"]:
        return _out(table(["ID", "Binary", "Host", "Zone", "Status", "State", "Disabled Reason"], [
            [n + 1, h["service"], h["name"], h["zone"], h["status"], h["state"], h.get("disabled_reason") or ""]
            for n, h in enumerate(state["hosts"])]))
    if args[:2] == ["service", "set"]:
        ops = args[2:]
        if len(ops) < 2:
            return _fail("openstack compute service set: <host> <service> are required", 2)
        return do("set_compute_service", {"host": ops[0], "service": ops[1], "enable": o.get("enable"),
                                          "disable": o.get("disable"), "reason": o.get("disable_reason")})
    return _fail("openstack compute: use 'compute service list|set'", 2)


def _hypervisor(state, ctx, args, o, do):
    if args[:1] == ["list"]:
        return _out(table(["Hypervisor Hostname", "State", "Status", "vCPUs used/total", "RAM used/total (GiB)", "Servers"], [
            [h["hostname"], "up" if h["status"] != "down" else "down", "enabled" if h["status"] != "disabled" else "disabled",
             f"{h['vcpus_used']}/{h['vcpus']}", f"{h['ram_used_gb']}/{h['ram_gb']}", h["vms"]] for h in state["hypervisors"]]))
    if args[:1] == ["show"] and len(args) > 1:
        h = next((x for x in state["hypervisors"] if x["hostname"] == args[1]), None)
        return _out(_kv({**h, "free_ram_gb": h["ram_gb"] - h["ram_used_gb"]})) if h else _fail(f"No hypervisor with a name or ID of '{args[1]}' exists.")
    return _fail("openstack hypervisor: use 'hypervisor list|show'", 2)


def _user(state, ctx, args, o, do):
    if args[:1] == ["list"]:
        return _out(table(["Name", "Default project", "Enabled"], [[u["name"], u["default_project"], u["enabled"]] for u in state["users"]]))
    if args[:1] == ["show"] and len(args) > 1:
        u = next((x for x in state["users"] if x["name"] == args[1]), None)
        return _out(_kv({"name": u["name"], "default_project": u["default_project"], "enabled": u["enabled"]})) if u else _fail(f"No user with a name or ID of '{args[1]}' exists.")
    if args[:1] == ["create"] and len(args) > 1:
        return do("create_user", {"name": args[1], "project": o.get("project") or ""})
    if args[:1] == ["set"] and len(args) > 1:
        if "enable" in o or "disable" in o:
            return do("set_user", {"user": args[1], "enable": o.get("enable"), "disable": o.get("disable")})
        return _fail("openstack user set: only --enable/--disable are modelled", 2)
    return _fail("openstack user: list | show | create [--project P] | set --enable|--disable are modelled", 2)


def _project(state, ctx, args, o, do):
    if args[:1] == ["list"]:
        return _out(table(["ID", "Name"], [[p["id"], p["name"]] for p in state["projects"]]))
    if args[:1] == ["show"] and len(args) > 1:
        p = next((x for x in state["projects"] if args[1] in (x["name"], x["id"])), None)
        return _out(_kv({"id": p["id"], "name": p["name"], "domain_id": "default", "enabled": True})) if p else _fail(f"No project with a name or ID of '{args[1]}' exists.")
    if args[:1] == ["create"] and len(args) > 1:
        return do("create_project", {"name": args[1]})
    return _fail("openstack project: list | create are modelled", 2)


def _role(state, ctx, args, o, do):
    verb, rest = (args[0] if args else ""), args[1:]
    if verb == "assignment" and rest[:1] == ["list"]:
        rows = [[a["role"], a["user"], a["project"]] for a in state["role_assignments"]
                if (not o.get("user") or a["user"] == o["user"]) and (not o.get("project") or a["project"] == o["project"])]
        return _out(table(["Role", "User", "Project"], rows))
    if verb == "list":
        return _out(table(["Name"], [[r] for r in state["roles"]]))
    if verb in ("add", "remove") and rest:
        if not (o.get("user") and o.get("project")):
            return _fail(f"openstack role {verb}: --user and --project are required", 2)
        return do("role_add" if verb == "add" else "role_remove", {"role": rest[0], "user": o["user"], "project": o["project"]})
    return _fail(f"openstack role: '{verb}' is not a recognized subcommand.", 2)


def _keypair(state, ctx, args, o, do):
    if args[:1] == ["list"]:
        return _out(table(["Name", "Fingerprint", "Type"], [[k["name"], k["fingerprint"], k["type"]] for k in state["keypairs"]]))
    if args[:1] == ["show"] and len(args) > 1:
        k = next((x for x in state["keypairs"] if x["name"] == args[1]), None)
        return _out(_kv({"name": k["name"], "fingerprint": k["fingerprint"], "type": k["type"]})) if k else _fail(f"No keypair with a name or ID of '{args[1]}' exists.")
    if args[:1] == ["create"] and len(args) > 1:
        return do("create_keypair", {"name": args[1]})
    if args[:1] == ["delete"] and len(args) > 1:
        return do("delete_keypair", {"name": args[1]})
    return _fail("openstack keypair: list | create | delete are modelled", 2)


def _stack(state, ctx, args, o, do):
    verb, rest = (args[0] if args else ""), args[1:]
    stacks = _scoped(state, state["heat_stacks"], ctx, o)
    params = {}
    for kv in o.get("parameter", []):
        k, _, v = kv.partition("=")
        params[k] = v
    if verb == "list":
        return _out(table(["ID", "Stack Name", "Stack Status", "Creation Time"], [[s["id"], s["name"], s["status"], s["created"]] for s in stacks]))
    if verb == "show" and rest:
        st = W._stack(state, rest[0], ctx)
        return _out(_kv({"stack_name": st["name"], "stack_status": st["status"], "stack_status_reason": st["reason"],
                         "parameters": st["parameters"]})) if st else _fail(f"Stack not found: {rest[0]}")
    if verb == "failures" and rest[:1] == ["list"] and len(rest) > 1:
        st = W._stack(state, rest[1], ctx)
        if not st:
            return _fail(f"Stack not found: {rest[1]}")
        bad = [r for r in st["resources"] if r["status"].endswith("FAILED")]
        if not bad:
            return _out(f"{st['name']}: no failed resources")
        return _out("\n".join(f"{st['name']}.{r['name']}:\n  resource_type: {r['type']}\n  status: {r['status']}\n  status_reason: |\n    {st['reason']}" for r in bad))
    if verb == "create" and rest:
        return do("create_heat_stack", {"name": rest[0], "parameters": params})
    if verb == "update" and rest:
        return do("update_heat_stack", {"name": rest[0], "parameters": params})
    if verb == "delete" and rest:
        return do("delete_heat_stack", {"name": rest[0]})
    return _fail(f"openstack stack: '{verb}' is not a recognized subcommand.", 2)


HELP = """Supported commands (python-openstackclient 6.6, release 2024.1; global: --os-username U --os-project-name P):
  global output options on listings and show commands: -c COLUMN (repeatable)  -f table|value|json|csv
  server list|show|create|delete|start|stop|reboot|resize|migrate --live-migration [--host H]
  server add|remove volume <server> <volume> [--device DEV]
  server add|remove floating ip <server> <ip>   server add|remove security group <server> <group>
  flavor list|show|create --vcpus N --ram MB --disk GB NAME|set --property k=v NAME|delete
  volume list|show|create [--size N] [--snapshot S]|set --size N <vol>|delete
  volume snapshot list|create --volume V [--force] NAME|delete
  network list|show|create NAME   subnet create --network N --subnet-range CIDR [--gateway IP|none] [--no-dhcp] NAME
  subnet list|show|set [--gateway IP|none] [--allocation-pool start=A,end=B] [--no-allocation-pool] [--dhcp|--no-dhcp]
  router list|show|create NAME|set --enable|--disable R|set --external-gateway NET|unset --external-gateway|add subnet R S|remove subnet R S
  security group list|show|create   security group rule list|create|delete
        (rule create [--protocol P] [--dst-port N[:M]] [--remote-ip CIDR] [--ingress|--egress] GROUP)
  floating ip list|show IP|create NET|delete IP|set --port SERVER IP
  image list|show|set [--public|--private|--shared|--community|--accept|--reject|--pending] IMG   image add project IMG PROJ   image member list IMG
  flavor list|show   quota show|set   compute service list|set [--enable|--disable --disable-reason R] HOST nova-compute
  hypervisor list|show   user list|show|create [--project P]|set --enable|--disable U   project list|show|create   role list|add|remove --user U --project P ROLE   role assignment list
  stack list|show|create|update|delete|failures list   keypair list|show|create|delete
Bastion (outside the cloud, 203.0.113.10): ping IP | ssh [-p N] user@IP | curl http(s)://IP[:port]/
"""
