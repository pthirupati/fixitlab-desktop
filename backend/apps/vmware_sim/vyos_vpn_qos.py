"""VyOS IPsec and QoS on top of the config tree: what `commit` refuses, and `show vpn ipsec sa` / `show vpn ike sa`.

The far end of a tunnel is not simulated: a committed peer whose configuration is complete shows as up.
"""
from __future__ import annotations


def tree_of(config: str) -> dict:
    """The `# set ...` lines of a configuration as nested dicts, a value being the last key."""
    tree: dict = {}
    for line in config.splitlines():
        line = line.strip()
        if not line.startswith("# set "):
            continue
        node = tree
        for word in line[len("# set "):].split():
            node = node.setdefault(word, {})
    return tree


def _get(tree, *path):
    for key in path:
        if not isinstance(tree, dict) or key not in tree:
            return None
        tree = tree[key]
    return tree


def _value(node) -> str:
    """A leaf as text, whether the tree stored it as a value or as a one-key node."""
    if isinstance(node, dict):
        return next(reversed(node), "")  # set twice: the later line wins
    return "" if node is None else str(node)


def _peers(tree: dict) -> dict:
    return _get(tree, "vpn", "ipsec", "site-to-site", "peer") or {}


def commit_errors(tree: dict) -> list[str]:
    errors = []
    shapers = _get(tree, "qos", "policy", "shaper") or {}
    for name, shaper in shapers.items():
        if _get(shaper, "default", "bandwidth") is None:
            errors.append(f"[ qos ]\nShaper policy \"{name}\": a default class with a bandwidth is required")
    policies = {p for kind in (_get(tree, "qos", "policy") or {}).values() if isinstance(kind, dict) for p in kind}
    for iface, conf in (_get(tree, "qos", "interface") or {}).items():
        for direction in ("egress", "ingress"):
            wanted = _value(_get(conf, direction))
            if wanted and wanted not in policies:
                errors.append(f"[ qos interface {iface} ]\nSelected QoS policy \"{wanted}\" does not exist!")
    ike = _get(tree, "vpn", "ipsec", "ike-group") or {}
    esp = _get(tree, "vpn", "ipsec", "esp-group") or {}
    for name, peer in _peers(tree).items():
        where = f"[ vpn ipsec site-to-site peer {name} ]\n"
        if not _value(_get(peer, "ike-group")):
            errors.append(where + "Missing ike-group on site-to-site peer")
        elif _value(_get(peer, "ike-group")) not in ike:
            errors.append(where + f"IKE group \"{_value(_get(peer, 'ike-group'))}\" does not exist")
        tunnels = _get(peer, "tunnel") or {}
        groups = [_value(_get(peer, "default-esp-group"))]
        groups += [_value(_get(t, "esp-group")) for t in tunnels.values()]
        if not any(groups):
            errors.append(where + "Missing esp-group on site-to-site peer")
        errors += [where + f"ESP group \"{g}\" does not exist" for g in groups if g and g not in esp]
        if _get(peer, "authentication") is None:
            errors.append(where + "Missing authentication on site-to-site peer")
    return errors


def _table(headers: list[str], rows: list[list[str]]) -> str:
    widths = [max(len(str(r[i])) for r in [headers] + rows) for i in range(len(headers))]
    lines = [headers, ["-" * w for w in widths]] + rows
    return "\n".join("  ".join(str(c).ljust(widths[i]) for i, c in enumerate(r)).rstrip() for r in lines)


def show(tree: dict, command: str) -> str:
    """`command` is "show vpn ipsec sa" or "show vpn ike sa"."""
    peers = _peers(tree)
    if not peers:
        return "IPsec is not configured"
    if command == "show vpn ike sa":
        rows = [[name, _value(_get(p, "remote-address")) or "-", "up", "IKEv2"] for name, p in peers.items()]
        return _table(["Peer", "Remote address", "State", "IKEVer"], rows)
    rows = []
    for name, peer in peers.items():
        remote = _value(_get(peer, "remote-address")) or "-"
        for number in sorted(_get(peer, "tunnel") or {"vti": {}}):
            conn = f"{name}-vti" if number == "vti" else f"{name}-tunnel-{number}"
            rows.append([conn, "up" if remote != "-" else "down", "0B/0B", "0/0", remote])
    return _table(["Connection", "State", "Bytes In/Out", "Packets In/Out", "Remote address"], rows)
