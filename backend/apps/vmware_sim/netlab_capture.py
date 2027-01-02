"""`tcpdump` on the network-lab hosts, with real libpcap files.

A capture runs in the background (`tcpdump ... -w FILE &`) and records the ping traffic that crosses its interface
until it is stopped with `kill %N` (or `pkill tcpdump`) or reaches `-c N`. Only ICMP echo traffic is captured, including requests that were never answered.
`tcpdump -r FILE` reads a capture back; `base64 FILE` prints it, to open in a real Wireshark.
"""
from __future__ import annotations

import base64
import ipaddress
import re
import struct
import time

from . import netlab_boot as boot

_LINK = "link-type EN10MB (Ethernet), snapshot length 262144 bytes"
_PRIMITIVES = {"icmp", "tcp", "udp", "arp", "ip"}
USAGE = "Usage: tcpdump [-n] [-i interface] [-c count] [-w file] [-r file] [expression] [&]"
_MAX_PACKETS = 200


def _parse_filter(words: list[str]) -> list[tuple[str, str]] | None:
    """[(primitive, value)] joined by `and`, or None for an expression that is not understood."""
    out, i = [], 0
    while i < len(words):
        w = words[i]
        if w == "and":
            i += 1
        elif w in _PRIMITIVES:
            out.append((w, ""))
            i += 1
        elif w in ("host", "port", "net", "src", "dst") and i + 1 < len(words):
            if w in ("src", "dst") and words[i + 1] == "host" and i + 2 < len(words):
                out.append((w, words[i + 2]))
                i += 3
            else:
                out.append((w, words[i + 1]))
                i += 2
        else:
            return None
    return out


def _matches(filters: list, src: str, dst: str) -> bool:
    for kind, value in filters:
        if kind in ("tcp", "udp", "arp", "port"):
            return False
        if kind == "host" and value not in (src, dst) or kind == "src" and value != src or kind == "dst" and value != dst:
            return False
        if kind == "net":
            try:
                net = ipaddress.ip_network(value, strict=False)
            except ValueError:
                return False
            if ipaddress.ip_address(src) not in net and ipaddress.ip_address(dst) not in net:
                return False
    return True


def _line(p: dict) -> str:
    stamp = time.strftime("%H:%M:%S", time.gmtime(p["t"])) + f".{int(p['t'] * 1e6) % 1000000:06d}"
    what = "request" if p["type"] == 8 else "reply"
    return f"{stamp} IP {p['src']} > {p['dst']}: ICMP echo {what}, id {p['id']}, seq {p['seq']}, length {p['size'] + 8}"


def _checksum(data: bytes) -> int:
    if len(data) % 2:
        data += b"\0"
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def pcap(packets: list[dict]) -> bytes:
    """The capture as a libpcap file (Ethernet, IPv4, ICMP echo)."""
    out = [struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 262144, 1)]
    for p in packets:
        src, dst = ipaddress.ip_address(p["src"]).packed, ipaddress.ip_address(p["dst"]).packed
        payload = bytes(i % 256 for i in range(min(p["size"], 1472)))
        icmp = struct.pack("!BBHHH", p["type"], 0, 0, p["id"], p["seq"]) + payload
        icmp = icmp[:2] + struct.pack("!H", _checksum(icmp)) + icmp[4:]
        ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(icmp), p["seq"], 0, 64, 1, 0, src, dst)
        ip = ip[:10] + struct.pack("!H", _checksum(ip)) + ip[12:]
        # Locally administered MAC addresses made from the IPv4 addresses.
        frame = b"\x02\x00" + dst + b"\x02\x00" + src + b"\x08\x00" + ip + icmp
        out.append(struct.pack("<IIII", int(p["t"]), int(p["t"] * 1e6) % 1000000, len(frame), len(frame)) + frame)
    return b"".join(out)


def _store(sh) -> dict:
    return sh.state.setdefault("captures", {}).setdefault(sh.dev_name, {"jobs": [], "files": {}, "seq": 0})


def _summary(job: dict) -> list[str]:
    n = len(job["packets"])
    word = "packet" if n == 1 else "packets"
    return [f"{n} {word} captured", f"{n} {word} received by filter", "0 packets dropped by kernel"]


def tcpdump(sh, args: list[str]) -> None:
    background = bool(args) and args[-1].endswith("&")
    if background:
        args = args[:-1] + ([args[-1][:-1]] if args[-1] != "&" else [])
    opts, words, i = {}, [], 0
    while i < len(args):
        a = args[i]
        if a in ("-i", "-c", "-w", "-r"):
            if i + 1 >= len(args):
                sh.fail(f"tcpdump: option requires an argument -- '{a[1]}'")
                return
            opts[a[1]] = args[i + 1]
            i += 2
        elif a in ("-n", "-nn", "-v", "-e"):
            i += 1
        elif a.startswith("-"):
            sh.fail(f"tcpdump: invalid option -- '{a.lstrip('-')}'")
            sh.say(USAGE)
            return
        else:
            words += a.split()
            i += 1
    filters = _parse_filter(words)
    if filters is None:
        sh.fail("tcpdump: can't parse filter expression: syntax error")
        return
    store = _store(sh)
    if "r" in opts:
        packets = store["files"].get(_path(opts["r"]))
        if packets is None:
            sh.fail(f"tcpdump: {opts['r']}: No such file or directory")
            return
        sh.say(f"reading from file {opts['r']}, {_LINK.replace(' bytes', '')}")
        shown = [p for p in packets if _matches(filters, p["src"], p["dst"])]
        sh.say(*[_line(p) for p in (shown[: int(opts["c"])] if opts.get("c", "").isdigit() else shown)])
        return
    iface = opts.get("i") or sh.primary()
    if iface not in sh.d["ifaces"]:
        sh.fail(f"tcpdump: {iface}: No such device exists")
        return
    if not background:
        sh.fail("(lab console: a capture in the foreground would block it. Add & to run it in the background, "
                "send traffic, then stop it with `kill %1`.)")
        return
    store["seq"] += 1
    count = int(opts["c"]) if opts.get("c", "").isdigit() else _MAX_PACKETS
    job = {"n": store["seq"], "iface": iface, "filters": filters, "count": min(count, _MAX_PACKETS),
           "file": _path(opts["w"]) if "w" in opts else "", "packets": [], "cmd": " ".join(["tcpdump", *args])}
    store["jobs"].append(job)
    if job["file"]:
        store["files"][job["file"]] = []
    sh.say(f"[{job['n']}] {4000 + job['n']}", f"tcpdump: listening on {iface}, {_LINK}")


def _path(name: str) -> str:
    return name if name.startswith("/") else f"/root/{name}"


def _finish(sh, store: dict, job: dict) -> None:
    store["jobs"].remove(job)
    if not job["file"]:
        sh.say(*[_line(p) for p in job["packets"]])
    sh.say(*_summary(job), f"[{job['n']}]+  Done                    {job['cmd']}")


def jobs(sh, args: list[str]) -> None:
    sh.say(*[f"[{j['n']}]+  Running                 {j['cmd']} &" for j in _store(sh)["jobs"]])


def kill(sh, args: list[str]) -> None:
    """`kill %N`, `kill PID` or `pkill tcpdump`."""
    store = _store(sh)
    targets = [a for a in args if not a.startswith("-")]
    if not targets:
        sh.fail("kill: usage: kill [-s sigspec | -n signum | -sigspec] pid | jobspec ...")
        return
    for t in targets:
        hits = [j for j in store["jobs"] if t == "tcpdump" or t == f"%{j['n']}" or t == str(4000 + j["n"])]
        if not hits:
            sh.fail(f"bash: kill: {t}: no such job" if t.startswith("%") else f"bash: kill: ({t}) - No such process")
        for job in list(hits):
            _finish(sh, store, job)


def base64_file(sh, args: list[str]) -> None:
    names = [a for a in args if not a.startswith("-")]
    packets = _store(sh)["files"].get(_path(names[0])) if names else None
    if packets is None:
        sh.fail(f"base64: {names[0] if names else '-'}: No such file or directory")
        return
    text = base64.b64encode(pcap(packets)).decode()
    sh.say(*re.findall(r".{1,76}", text))


def record(sh, ip: str, res: dict, size: int, seqs: list[int]) -> None:
    """Add one ping's echo requests and replies (for the sequence numbers that were answered) to every running
    capture on an interface they crossed."""
    captures = sh.state.get("captures") or {}
    hops = (res.get("fwd") or {}).get("hops", []) + (res.get("rev") or {}).get("hops", [])
    if not captures or not hops:
        return
    source = sh.d["ifaces"][hops[0]["out_if"]]["ip"] if hops[0]["out_if"] in sh.d["ifaces"] else sh.d["ifaces"][sh.primary()]["ip"]
    ident, now = 1 + int(boot.clock()) % 60000, boot.clock()
    for dev, store in captures.items():
        for job in list(store["jobs"]):
            if not any(h["from"] == dev and h["out_if"] == job["iface"] for h in hops):
                continue
            for seq in seqs:
                for kind, src, dst, late in ((8, source, ip, 0.0), (0, ip, source, 0.0005)):
                    if len(job["packets"]) < job["count"] and _matches(job["filters"], src, dst):
                        job["packets"].append({"t": now + seq + late, "src": src, "dst": dst, "type": kind,
                                               "id": ident, "seq": seq, "size": size})
            if job["file"]:
                store["files"][job["file"]] = list(job["packets"])
            if len(job["packets"]) >= job["count"]:
                store["jobs"].remove(job)


def record_lost(sh, ip: str, res: dict, size: int, seqs: list[int]) -> None:
    """The same for an unanswered ping: requests on the interfaces they reached, replies only where one got to.
    This is what lets a capture tell "the request never arrived" from "it arrived and nothing came back"."""
    captures = sh.state.get("captures") or {}
    out = (res.get("fwd") or {}).get("hops", [])
    if not captures or not out:
        return
    source = sh.d["ifaces"][out[0]["out_if"]]["ip"] if out[0]["out_if"] in sh.d["ifaces"] else sh.d["ifaces"][sh.primary()]["ip"]
    ident, now = 1 + int(boot.clock()) % 60000, boot.clock()
    directions = ((8, source, ip, out, 0.0), (0, ip, source, (res.get("rev") or {}).get("hops", []), 0.0005))
    for dev, store in captures.items():
        for job in list(store["jobs"]):
            seen = [(kind, src, dst, late) for kind, src, dst, hops, late in directions
                    if any((h["from"], h["out_if"]) == (dev, job["iface"]) or (h["dev"], h["in_if"]) == (dev, job["iface"]) for h in hops)]
            if not seen:
                continue
            for seq in seqs:
                for kind, src, dst, late in seen:
                    if len(job["packets"]) < job["count"] and _matches(job["filters"], src, dst):
                        job["packets"].append({"t": now + seq + late, "src": src, "dst": dst, "type": kind,
                                               "id": ident, "seq": seq, "size": size})
            if job["file"]:
                store["files"][job["file"]] = list(job["packets"])
            if len(job["packets"]) >= job["count"]:
                store["jobs"].remove(job)
