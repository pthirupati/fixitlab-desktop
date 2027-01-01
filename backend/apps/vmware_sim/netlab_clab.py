"""
containerlab topology files (`*.clab.yml`) imported into the netlab free-play sandbox.

Only what the model can honestly simulate is accepted: `linux` hosts (with their `exec` commands), Cisco IOL / CSR style
routers and IOL L2 switches (with an inline `startup-config`), and `bridge` / `ovs-bridge` nodes as plain switches.
An `nginx` or `httpd` image listens on port 80; other images listen on nothing.
Every other kind, node key or link type is refused by name; an import is all or nothing.
"""

from __future__ import annotations

import copy
import re

import yaml

from . import netlab_boot as boot
from . import netlab_cisco as cisco
from . import netlab_linux as linux
from . import netlab_model as nm

MAX_CHARS, MAX_NODES, MAX_LINKS = 20000, 20, 40
ROUTER_KINDS = ("cisco_iol", "cisco_csr1000v", "vr-cisco_csr1000v", "vr-csr", "cisco_c8000v", "cisco_c8000")
SWITCH_KINDS = ("bridge", "ovs-bridge")
NODE_KEYS = {"kind", "image", "type", "exec", "startup-config", "group", "labels"}
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,30}")


class ClabError(ValueError):
    pass


def _mapping(value, what: str) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ClabError(f"{what} must be a mapping")
    return value


def _parse(text: str) -> tuple[str, dict, list]:
    if not text.strip():
        raise ClabError("paste the contents of a .clab.yml topology file")
    if len(text) > MAX_CHARS:
        raise ClabError(f"topology file is too large (limit {MAX_CHARS} characters)")
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        raise ClabError("YAML error" + (f" on line {mark.line + 1}" if mark else "") + f": {getattr(exc, 'problem', 'cannot parse the file')}") from None
    doc = _mapping(doc, "the file")
    name = str(doc.get("name") or "")
    if not name:
        raise ClabError("missing required field `name`")
    extra = set(doc) - {"name", "topology", "prefix"}
    if extra:
        raise ClabError(f"top-level key `{sorted(map(str, extra))[0]}` is not modelled (modelled: name, prefix, topology)")
    topo = _mapping(doc.get("topology"), "`topology`")
    extra = set(topo) - {"nodes", "links", "kinds", "defaults"}
    if extra:
        raise ClabError(f"`topology.{sorted(map(str, extra))[0]}` is not modelled (modelled: nodes, links, kinds, defaults)")
    raw = _mapping(topo.get("nodes"), "`topology.nodes`")
    if not raw:
        raise ClabError("`topology.nodes` is empty")
    if len(raw) > MAX_NODES:
        raise ClabError(f"too many nodes (limit {MAX_NODES})")
    defaults = _mapping(topo.get("defaults"), "`topology.defaults`")
    kinds = _mapping(topo.get("kinds"), "`topology.kinds`")
    nodes = {}
    for node, body in raw.items():
        node = str(node)
        if not NAME_RE.fullmatch(node):
            raise ClabError(f"invalid node name `{node}`")
        body = _mapping(body, f"node `{node}`")
        kind = str(body.get("kind") or defaults.get("kind") or "")
        if not kind:
            raise ClabError(f"node `{node}` has no `kind`")
        merged = {**defaults, **_mapping(kinds.get(kind), f"`topology.kinds.{kind}`"), **body, "kind": kind}
        extra = set(merged) - NODE_KEYS
        if extra:
            raise ClabError(f"node `{node}`: `{sorted(map(str, extra))[0]}` is not modelled (modelled: {', '.join(sorted(NODE_KEYS))})")
        if kind == "linux":
            if merged.get("startup-config"):
                raise ClabError(f"node `{node}`: kind linux takes `exec`, not `startup-config`")
        elif kind in ROUTER_KINDS or kind in SWITCH_KINDS:
            if merged.get("exec"):
                raise ClabError(f"node `{node}`: `exec` is only modelled for kind linux")
        else:
            raise ClabError(f"node `{node}`: kind `{kind}` is not modelled. This lab simulates linux, {', '.join(ROUTER_KINDS)}, bridge and ovs-bridge.")
        nodes[node] = merged
    links = topo.get("links") or []
    if not isinstance(links, list):
        raise ClabError("`topology.links` must be a list")
    if len(links) > MAX_LINKS:
        raise ClabError(f"too many links (limit {MAX_LINKS})")
    return name, nodes, [_endpoints(n, lk, nodes) for n, lk in enumerate(links, 1)]


def _endpoints(number: int, link, nodes: dict) -> list[tuple[str, str]]:
    link = _mapping(link, f"link {number}")
    if link.get("type", "veth") != "veth":
        raise ClabError(f"link {number}: link type `{link.get('type')}` is not modelled (veth only)")
    extra = set(link) - {"type", "endpoints"}
    if extra:
        raise ClabError(f"link {number}: `{sorted(map(str, extra))[0]}` is not modelled")
    ends = link.get("endpoints")
    if not isinstance(ends, list) or len(ends) != 2:
        raise ClabError(f"link {number}: `endpoints` must list exactly two ends")
    out = []
    for end in ends:
        if isinstance(end, dict):
            node, iface = str(end.get("node") or ""), str(end.get("interface") or "")
        else:
            node, _, iface = str(end).partition(":")
        if node in ("host", "mgmt-net", "macvlan"):
            raise ClabError(f"link {number}: `{node}:` endpoints (the machine running containerlab) are not modelled")
        if node not in nodes:
            raise ClabError(f"link {number}: unknown node `{node}`")
        out.append((node, _ifname(number, node, nodes[node]["kind"], iface)))
    return out


def _ifname(number: int, node: str, kind: str, iface: str) -> str:
    """linux keeps its names; on routers and switches ethN / EthernetX/Y / eX/Y become Gi<X>/<Y>."""
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9/._-]{0,14}", iface):
        raise ClabError(f"link {number}: invalid interface name `{iface}` on {node}")
    if iface in ("eth0", "Ethernet0/0", "e0/0"):
        raise ClabError(f"link {number}: {node}:{iface} is the management interface, containerlab reserves it")
    if kind == "linux":
        return iface
    m = re.fullmatch(r"(?:eth|Gi|GigabitEthernet)(\d+)", iface)
    if m:
        return f"Gi0/{int(m.group(1))}"
    m = re.fullmatch(r"(?:Ethernet|e|Et|Gi|GigabitEthernet)(\d+)/(\d+)", iface)
    if m:
        return f"Gi{int(m.group(1))}/{int(m.group(2))}"
    if kind in SWITCH_KINDS:
        return f"Gi1/{number}"  # a bridge port can be called anything
    raise ClabError(f"link {number}: interface `{iface}` on {node} is not a name this lab can map (use ethN or EthernetX/Y)")


def build(text: str) -> tuple[dict, str]:
    """A fresh netlab state for the topology, plus the message to show. Raises ClabError and changes nothing on any problem."""
    name, nodes, links = _parse(text)
    ports: dict[str, list[str]] = {n: [] for n in nodes}
    for ends in links:
        for node, iface in ends:
            if iface in ports[node]:
                raise ClabError(f"interface {node}:{iface} is used by more than one link")
            ports[node].append(iface)

    state = nm.new_state()
    state["scroll"] = {}
    for node, body in nodes.items():
        kind = body["kind"]
        if kind == "linux":
            image = str(body.get("image") or "").rsplit("/", 1)[-1].split(":")[0]
            dev = nm.add_host(state, node, iface=(ports[node] or ["eth0"])[0], role="Linux container",
                              services=[80] if image in ("nginx", "httpd") else [])
            for extra in ports[node][1:]:
                nm.add_iface(dev, extra)
        elif kind in SWITCH_KINDS or (kind == "cisco_iol" and str(body.get("type") or "").lower() == "l2"):
            nm.add_switch(state, node, ports[node] or ["Gi0/1"])
        else:
            nm.add_router(state, node, {p: None for p in ports[node]})
    for (a, ia), (b, ib) in links:
        nm.link(state, a, ia, b, ib)

    for node, body in nodes.items():
        if body["kind"] == "linux":
            cmds = body.get("exec") or []
            if not isinstance(cmds, list):
                raise ClabError(f"node `{node}`: `exec` must be a list of commands")
            for line in map(str, cmds[:50]):
                res = linux.run(state, node, line)
                if not res["ok"]:
                    raise ClabError(f"node `{node}` exec `{line}` failed: {res['out']}")
        elif body.get("startup-config"):
            config = str(body["startup-config"])
            if "\n" not in config:
                raise ClabError(f"node `{node}`: a startup-config file path cannot be read here; put the configuration inline (a `|` block)")
            if state["devices"][node]["os"] != "ios" or body["kind"] in SWITCH_KINDS:
                raise ClabError(f"node `{node}`: a bridge has no startup-config")
            lines = [x for x in config.splitlines() if x.strip() not in ("", "end") and not x.strip().startswith("!")]
            for line in ["enable", "configure terminal", *lines, "end"]:
                res = cisco.run(state, node, line)
                if not res["ok"]:
                    raise ClabError(f"node `{node}` startup-config line `{line.strip()}` was rejected: {res['out']}")
    state["cli"] = {}

    state["layout"] = {n: [110 + (i % 5) * 190, 110 + (i // 5) * 160] for i, n in enumerate(nodes)}
    state["console"] = next(iter(nodes))
    state["baseline"] = copy.deepcopy(state["devices"])
    boot.snapshot_all(state)
    state["goal"] = {"kind": "free", "title": f"containerlab: {name}",
                     "objective": f"Imported containerlab topology `{name}`. The containerlab management network (eth0) is not modelled."}
    renamed = any(k != "linux" for k in (b["kind"] for b in nodes.values()))
    note = " Router and switch interfaces are named GiX/Y here (ethN is Gi0/N)." if renamed else ""
    return state, f"Imported {name}: {len(nodes)} nodes, {len(links)} links.{note}"
