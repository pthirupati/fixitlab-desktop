"""Graded Wireshark / packet-analysis labs.

A lab = a synthetic deterministic capture (wireshark_scenarios*) + a checklist graded on SESSION STATE:
  * the display filters / capture filter the learner really applied (`filter_log`, replayed against the capture so a
    task can ask "did a filter show exactly these frames"),
  * Statistics actions run (`stats_log`: Conversations, I/O graph),
  * streams followed, packets selected or marked,
  * FINDINGS the learner records in the Findings panel (frame numbers, tcp.stream index, hosts, root cause).
The expected answers are DERIVED from the capture's own frames and analysis fields (never typed in as constants where the
capture can supply them) and a wrong conclusion fails its task. A filter alone never passes a lab.

Everything is simulation: the captures are not real pcaps, and the engine models Wireshark's display filter language and
its TCP expert analysis, not its full dissector set (see LIMITATIONS).
"""

from __future__ import annotations

import functools
import ipaddress
import re
from collections import Counter

from . import graded_labs
from . import wireshark_dfilter as dfl
from .wireshark_captures import Capture

LABS = graded_labs.LabSet("wireshark", families=("wireshark_labs_defs", "wireshark_labs_practice"))

SPEC: dict[str, dict] = {}     # slug -> {capture, findings, point, initial_capture_filter}

LIMITATIONS = [
    "The capture is a synthetic, deterministic script of frames, not a real pcap; it is the same on every run.",
    "Display filters follow Wireshark's grammar (checked against wiki.wireshark.org/DisplayFilters and the field names in "
    "the display filter reference), but only the fields this lab knows exist; the dissector is not Wireshark's.",
    "TCP expert flags are produced by a simplified re-implementation of Wireshark's sequence analysis (no SACK, window scaling, "
    "keep-alive or window-full detection) and timings are scripted.",
    "Statistics (Conversations, I/O graph) are computed from the scripted capture; byte counts are scaled down from real incidents.",
]

SEEN_CAP = 300


# ---------------------------------------------------------------------------------------------------- capture access

def _builders() -> dict:
    from . import wireshark_scenarios as a
    from . import wireshark_scenarios_b as b
    return {
        "ws-tcp-retrans": a.tcp_retrans, "ws-tcp-zero-window": a.tcp_zero_window,
        "wireshark-diagnose-tcp-retransmission": a.tcp_handshake_fail, "ws-dns-filter": a.dns_failures,
        "ws-tls-handshake": a.tls_failures, "ws-http-filter": a.http_errors,
        "wireshark-follow-tcp-stream": a.cleartext_login, "wireshark-isolate-conversation": b.exfil,
        "ws-beacon-iograph": b.beacon, "ws-arp-spoof": b.arp_spoof, "ws-dhcp-failure": b.dhcp_failures,
        "ws-malformed-packet": b.malformed, "wireshark-find-http-traffic": b.http_latency,
        "wireshark-fix-wrong-capture-filter": b.capture_filter,
    }


@functools.lru_cache(maxsize=32)
def capture_for(slug: str) -> Capture:
    builders = _builders()
    if slug.lower() in builders:
        return builders[slug.lower()]()
    from . import wireshark_labs_practice as composed
    return composed.capture(slug.lower())


def has_lab(slug: str | None) -> bool:
    return LABS.has_lab(slug)


def _cap(state: dict) -> Capture:
    return capture_for(state["lab_slug"])


# ---------------------------------------------------------------------------------------------------- field helpers

def fv(pkt: dict, name: str):
    """First value of a stored field, or None."""
    v = (pkt.get("fields") or {}).get(name)
    return (v[0] if isinstance(v, list) and v else v) if v is not None else None


def has(pkt: dict, name: str) -> bool:
    return bool((pkt.get("fields") or {}).get(name))


def nos(cap: Capture, pred) -> set:
    return {p["no"] for p in cap.pkts if pred(p)}


def stream_of(pkt: dict):
    return fv(pkt, "tcp.stream") if fv(pkt, "tcp.stream") is not None else fv(pkt, "udp.stream")


def stream_nos(cap: Capture, idx: int, l4: str = "tcp") -> set:
    return nos(cap, lambda p: fv(p, f"{l4}.stream") == idx)


_RFC1918 = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]


def is_private(ip: str) -> bool:
    """RFC 1918 only. (ipaddress.is_private also covers the documentation ranges the external hosts use.)"""
    a = ipaddress.ip_address(ip)
    return any(a in n for n in _RFC1918)


# ---------------------------------------------------------------------------------------------------- state replay

def _eng():
    from . import wireshark_engine as eng
    return eng


def captured_nos(state: dict, cf: str | None = None) -> set:
    eng = _eng()
    cf = state.get("capture_filter", "") if cf is None else cf
    return {p["no"] for p in _cap(state).pkts if eng.matches_capture_filter(p, cf)}


def filter_sets(state: dict) -> list[set]:
    """The set of frames each display filter the learner applied showed, replayed against the capture."""
    eng = _eng()
    out = []
    pkts = _cap(state).pkts
    for e in state.get("filter_log") or []:
        cf = e.get("cf", "")
        try:
            out.append({p["no"] for p in pkts if eng.matches_capture_filter(p, cf)
                        and dfl.matches(p, e["expr"], marked=set(e.get("marked") or ()))})
        except dfl.FilterError:
            continue
    return out


def covers(state: dict, target: set, within: set, what: str) -> tuple[bool, str]:
    """Some filters the learner applied, each showing ONLY frames in `within`, together show every frame in `target`."""
    if not target:
        return False, "this lab's capture has no such frames (internal error)"
    sets = filter_sets(state)
    if not sets:
        return False, f"apply a display filter that shows {what}"
    good = [s for s in sets if s and s <= within]
    if not good:
        return False, (f"no filter you applied showed only {what}: every one also showed unrelated frames "
                       f"(or nothing); narrow it")
    missing = target - set().union(*good)
    if missing:
        return False, f"your narrowed filters do not yet show all of {what} ({len(target) - len(missing)} of {len(target)} so far)"
    return True, ""


def _pr(s: set, target: set) -> tuple[float, float]:
    inter = len(s & target)
    return (inter / len(s) if s else 0.0), (inter / len(target) if target else 0.0)


def isolates(state: dict, target: set, what: str, prec=0.95, rec=0.95) -> tuple[bool, str]:
    sets = filter_sets(state)
    if not sets:
        return False, f"apply a display filter that isolates {what}"
    for s in sets:
        p, r = _pr(s, target)
        if p >= prec and r >= rec:
            return True, ""
    best = max(((_pr(s, target)) for s in sets), key=lambda x: x[0] * x[1])
    if best[1] < rec:
        return False, f"your closest filter misses part of {what} (it shows {best[1]:.0%} of it)"
    return False, f"your closest filter shows {what} but also other traffic ({best[0]:.0%} of what it shows is on target)"


def io_isolates(state: dict, target: set, what: str, interval_max: float, prec=0.95, rec=0.95) -> tuple[bool, str]:
    eng = _eng()
    entries = [e for e in (state.get("stats_log") or []) if e.get("kind") == "io_graph"]
    if not entries:
        return False, f"open Statistics > I/O Graph and plot {what}"
    pkts = _cap(state).pkts
    near = False
    for e in entries:
        try:
            s = {p["no"] for p in pkts if eng.matches_capture_filter(p, e.get("cf", "")) and dfl.matches(p, e.get("filter", ""))}
        except dfl.FilterError:
            continue
        p, r = _pr(s, target)
        if p >= prec and r >= rec:
            if e.get("interval", 1) <= interval_max:
                return True, ""
            near = True
    if near:
        return False, f"your I/O graph filter is right but its interval is too coarse to see the pattern (use {interval_max:g} s or less)"
    return False, f"no I/O graph you plotted isolated {what}; give the graph a display filter for just that traffic"


def stats_opened(state: dict, kind: str, types=None) -> bool:
    return any(e.get("kind") == kind and (types is None or e.get("type") in types) for e in (state.get("stats_log") or []))


def followed(state: dict, idx: int, l4: str = "tcp") -> bool:
    return any(f == [l4, idx] or f == (l4, idx) for f in (state.get("follow_log") or []))


def seen(state: dict, no: int) -> bool:
    return no in (state.get("selected_log") or []) or no in (state.get("marked_packets") or [])


# ---------------------------------------------------------------------------------------------------- findings

def _norm_date(v: str) -> str:
    d = re.findall(r"\d+", str(v))
    if len(d) >= 3:
        y, m, dd = d[0], d[1], d[2]
        if len(y) == 2:
            y = "20" + y
        if len(y) == 4:
            return f"{y}-{int(m):02d}-{int(dd):02d}"
        if len(dd) == 4:   # dd/mm/yyyy
            return f"{dd}-{int(m):02d}-{int(y):02d}"
    return str(v).strip().lower()


def finding_ok(state: dict, fid: str, truth, label: str, tol: float = 0, kind: str = "int") -> tuple[bool, str]:
    got = (state.get("findings") or {}).get(fid)
    if got is None or got == "":
        return False, f"record '{label}' in the Findings panel"
    try:
        if kind == "int":
            ok = abs(int(got) - int(truth)) <= tol
        elif kind == "pct":
            ok = abs(int(got) - int(truth)) <= max(1, abs(int(truth)) * tol)
        elif kind == "date":
            ok = _norm_date(got) == _norm_date(truth)
        else:
            def norm(x):
                x = str(x).strip().lower()
                return re.sub(r"[:\-.]", "", x) if re.fullmatch(r"[0-9a-f]{2}([:\-.]?[0-9a-f]{2}){5}", x) else x
            ok = norm(got) == norm(truth)
    except (TypeError, ValueError):
        ok = False
    if not ok:
        return False, (f"'{label}' as you recorded it does not match what the capture shows; "
                       f"go back to the packets and re-check it")
    return True, ""


def need(*results: tuple[bool, str]) -> tuple[bool, str]:
    for ok, why in results:
        if not ok:
            return False, why
    return True, ""


def frame_finding(state: dict, fid: str, truth: int, label: str) -> tuple[bool, str]:
    ok, why = finding_ok(state, fid, truth, label)
    if not ok:
        return ok, why
    if not seen(state, int(truth)):
        return False, f"you recorded the right frame for '{label}' but never opened it: select that packet and read its details"
    return True, ""


def _kept(state: dict, target: set, what: str) -> tuple[bool, str]:
    miss = target - captured_nos(state)
    if miss:
        return False, f"the capture filter '{state.get('capture_filter', '')}' discarded {what}: evidence must stay in the capture"
    return True, ""


# ---------------------------------------------------------------------------------------------------- registration

def opts(*pairs):
    return [{"v": v, "label": t} for v, t in pairs]


def reg(slug: str, *, title: str, ticket: str, findings: list, tasks: list, constraints=None,
        initial_capture_filter: str = "", limitations=None) -> None:
    SPEC[slug] = {"findings": findings, "initial_capture_filter": initial_capture_filter}

    def setup(state, _slug=slug):
        state["lab_slug"] = _slug
        state["all_packets"] = []              # graded labs derive the wire from the lab capture; nothing is stored
        state["capture_filter"] = initial_capture_filter
        state["display_filter"] = ""
        state["findings"], state["filter_log"], state["stats_log"] = {}, [], []
        state["follow_log"], state["selected_log"], state["marked_packets"] = [], [], []
        state["task"] = ticket
        state["validation"] = {}
        cap = capture_for(_slug)
        state["hosts"] = dict(cap.hosts)

    LABS.register(slug, title=title, ticket=ticket, setup=setup, tasks=tasks, constraints=constraints,
                  limitations=(limitations or []) + LIMITATIONS)


def findings_schema(slug: str, cap: Capture) -> list[dict]:
    out = []
    for f in SPEC[slug]["findings"]:
        item = {k: v for k, v in f.items() if k != "options"}
        o = f.get("options")
        if callable(o):
            o = o(cap)
        if o:
            item["options"] = o
        out.append(item)
    return out


def slot_choice(fid: str, label: str, options, ftype="choice") -> dict:
    return {"id": fid, "label": label, "type": ftype, "options": options}


def slot(fid: str, label: str, ftype: str) -> dict:
    return {"id": fid, "label": label, "type": ftype}


def names_of(field: str):
    def fn(cap: Capture):
        seen_, out = set(), []
        for p in cap.pkts:
            for v in (p["fields"].get(field) if isinstance(p["fields"].get(field), list) else [p["fields"].get(field)]):
                if v and v not in seen_:
                    seen_.add(v)
                    out.append({"v": v, "label": v})
        return out
    return fn


def task_ids(*ids):
    return ids


def lab_block(state: dict, slug: str) -> dict | None:
    blk = LABS.lab_block(state, slug)
    if blk is None:
        return None
    cap = capture_for(slug)
    blk["findings"] = findings_schema(slug, cap)
    blk["recorded"] = dict(state.get("findings") or {})
    blk["capture_point"] = cap.point
    blk["synthetic"] = True
    blk["limitations"] = LABS.labs[slug]["limitations"]
    return blk


def validate(state: dict, slug: str):
    return LABS.validate(state, slug)


def counts(items) -> Counter:
    return Counter(items)
