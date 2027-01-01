"""The company's server network, as the practice consoles that look at a network see it.

Nmap and Wireshark keep their own practice segments. In an ungraded environment they also see the company's machines,
in the state this environment has put them in: a machine that went down does not answer, a stopped service has its port
closed and a distributed firewall rule filters it. A graded lab's segment is its own and is never touched.

Everything here is simulated: no packet is sent.
"""
from __future__ import annotations

from apps.labs.provisioner.simulation import company_env, event_bus, sim_store

from . import company_net, nmap_model

SUBNET = "10.20.30.0/24"
# machine -> (address, operating system, [(port, service, product, systemd unit)])
_MACHINES = {
    "web-prod-01": ("10.20.30.41", [(22, "ssh", "OpenSSH", "sshd"), (80, "http", "nginx", "nginx"),
                                    (443, "https", "nginx", "nginx")]),
    "api-prod-01": ("10.20.30.42", [(22, "ssh", "OpenSSH", "sshd"), (8080, "http-proxy", "Orders API", "app")]),
    "db-prod-01": ("10.20.30.43", [(22, "ssh", "OpenSSH", "sshd"), (5432, "postgresql", "PostgreSQL DB", "postgresql")]),
    "monitor-prod-01": ("10.20.30.44", [(22, "ssh", "OpenSSH", "sshd"), (3000, "http", "Grafana", "grafana-server"),
                                        (9090, "http", "Prometheus", "prometheus")]),
}


def machines(env_id) -> list[dict]:
    """Each company machine with whether it answers and the state of each of its ports."""
    stopped = {(f["name"], f["unit"]) for f in event_bus.faults(env_id) if f.get("unit")}
    out = []
    for name, (ip, ports) in _MACHINES.items():
        live = not company_env.outage(env_id, name)
        listed = []
        for number, service, product, unit in ports:
            state = "closed" if (name, unit) in stopped else "open"
            if company_net.firewall_block(env_id, name, {22: "SSH", 80: "HTTP", 443: "HTTPS", 5432: "PostgreSQL"}.get(
                    number, str(number))):
                state = "filtered"
            listed.append({"port": number, "service": service, "product": product, "state": state})
        out.append({"name": name, "ip": ip, "up": live, "ports": listed})
    return out


def _scored(env_id) -> bool:
    """A scored lab sees only its own segment."""
    from apps.itsm.change import is_scored

    return is_scored(env_id)


def join_nmap(env_id, state: dict) -> None:
    """Put the company's machines, as they are now, on the scanner's practice network."""
    if state.get("graded") or _scored(env_id):
        return
    inv = state["inventory"]
    networks = inv.get("networks") or [inv["subnet"]]
    inv["networks"] = [*networks, SUBNET] if SUBNET not in networks else networks
    others = [h for h in inv["hosts"] if not h.get("company")]
    added = []
    for number, m in enumerate(machines(env_id), 1):
        ports = [nmap_model.port(p["port"], p["state"], p["service"], "", p["product"]) for p in m["ports"]]
        host = nmap_model.host(m["ip"], f"{m['name']}.fixitlab.local", f"00:50:56:20:30:{number:02x}", "VMware, Inc.",
                               "Linux 5.14", "linux", ports, live=m["up"])
        host["company"] = True
        added.append(host)
    inv["hosts"] = others + added


def wire(env_id, first_no: int, first_time: float, packet) -> list[dict]:
    """One connection attempt to each company service, as the machines are now. ``packet`` builds one packet."""
    # Only a real environment has the company on its wire; a bare console keeps its own capture.
    if sim_store._uuid(env_id) is None or _scored(env_id):  # noqa: SLF001
        return []
    out: list[dict] = []
    number, at, client = first_no, first_time, "10.20.30.200"
    for stream, m in enumerate(machines(env_id), 100):
        port = m["ports"][-1]
        source = 50000 + stream

        def send(src, dst, sport, dport, flags, note, step=0.001):
            nonlocal number, at
            at += step
            out.append(packet(number, at, src, dst, "TCP", sport, dport, 66, note, flags=flags, stream=stream))
            number += 1

        head = f"{source} → {port['port']}"
        send(client, m["ip"], source, port["port"], "SYN", f"{head} [SYN] Seq=0 ({m['name']})")
        if not m["up"] or port["state"] == "filtered":
            for wait in (1.0, 2.0):
                send(client, m["ip"], source, port["port"], "SYN", f"[TCP Retransmission] {head} [SYN] Seq=0", wait)
        elif port["state"] == "closed":
            send(m["ip"], client, port["port"], source, "RST, ACK", f"{port['port']} → {source} [RST, ACK] Seq=1")
        else:
            send(m["ip"], client, port["port"], source, "SYN, ACK", f"{port['port']} → {source} [SYN, ACK] Seq=0 Ack=1")
            send(client, m["ip"], source, port["port"], "ACK", f"{head} [ACK] Seq=1 Ack=1")
    return out
