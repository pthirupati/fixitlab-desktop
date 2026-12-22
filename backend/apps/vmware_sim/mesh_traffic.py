"""Deterministic request routing over the applied Istio-like objects: a MODEL of sidecar/gateway behaviour, not Envoy.

Models: client-side VirtualService/DestinationRule routing (only for clients WITH a sidecar), subsets, weights, header/uri
matches (first match wins), retries/timeouts/fault abort, round-robin load balancing, outlier detection (ejection), connection
pool overflow, auto-mTLS vs DestinationRule tls mode, server-side PeerAuthentication (STRICT/PERMISSIVE/DISABLE, workload >
namespace > mesh precedence, port level), AuthorizationPolicy (CUSTOM skipped; DENY, then ALLOW), Sidecar egress visibility,
outbound traffic policy with ServiceEntry, and Gateway + VirtualService for ingress. Response flags follow Envoy's names.
Everything is a pure function of the state; weighted choice uses a low-discrepancy sequence so counts are reproducible.
"""

from __future__ import annotations

import math
import re
from typing import Any

from .cfglab import parse_duration
from .mesh_model import fqdn, host_matches

ROOT_NS = "istio-system"
PHI = 0.6180339887498949
BODY = {"NR": "", "UH": "no healthy upstream", "UC": "upstream connect error or disconnect/reset before headers. reset reason: connection termination",
        "UT": "upstream request timeout", "UO": "upstream connect error or disconnect/reset before headers. reset reason: overflow",
        "UF": "upstream connect error or disconnect/reset before headers. reset reason: connection failure"}
DETAIL = {"NR": "route_not_found", "UH": "no_healthy_upstream", "UC": "upstream_reset_before_response_started{connection_termination}",
          "UT": "response_timeout", "UO": "upstream_reset_before_response_started{overflow}",
          "UF": "upstream_reset_before_response_started{connection_failure}", "-": "via_upstream"}
DEFAULT_RETRY_ON = {"connect-failure", "refused-stream"}


class Net:
    """Everything one `curl` run needs; counters live only for the run (deterministic)."""

    def __init__(self, state: dict):
        self.state, self.objs, self.cl, self.world = dict(state), state["objs"], state["cluster"], state["world"]
        self.rr: dict = {}
        self.consec: dict = {}
        self.ejected: set = set()
        self.pod_reqs: dict = {}
        self.mirrored: dict[str, int] = {}      # shadow deliveries: "<deploy>" and "<deploy>/<version>"
        self.hits: dict[str, int] = {}          # "<deploy>" and "<deploy>/<version>" -> delivered requests
        self.seq = 0
        self.logs: list[tuple[str, str]] = []   # (pod key, line)
        self.mode = (state.get("meshconfig") or {}).get("outbound", "ALLOW_ANY")

    def of(self, kind: str):
        return [o for o in self.objs.values() if o["kind"] == kind]

    def pods_of(self, svc_key: str) -> list[dict]:
        ns = svc_key.split("/")[0]
        sel = self.world["services"][svc_key]["selector"]
        return [p for pl in self.cl["pods"].values() for p in pl if p["ns"] == ns and p["labels"].items() >= sel.items()]

    def log(self, pod: dict, line: str) -> None:
        self.logs.append((f"{pod['ns']}/{pod['name']}", line))


def resp(code: int, flags: str = "-", body: str = "", **kw) -> dict:
    return {"code": code, "flags": flags, "body": body, "headers": kw.pop("headers", {}), "exit": kw.pop("exit", 0), "notes": kw.pop("notes", []),
            "latency": kw.pop("latency", 1), "version": kw.pop("version", ""), "pod": kw.pop("pod", ""), "mtls": kw.pop("mtls", None), **kw}


def dur_s(v: Any, default: float | None = None) -> float | None:
    if v is None:
        return default
    try:
        return parse_duration(v)
    except ValueError:
        return default


def _lowdisc(k: int) -> float:
    return (k * PHI) % 1.0


# ------------------------------------------------------------------------------------------------ lookup

def resolve(net: Net, host: str, src_ns: str):
    fq = fqdn(host, src_ns)
    if fq.count(".") >= 4 and fq.endswith(".svc.cluster.local"):
        n, ns = fq.split(".")[0], fq.split(".")[1]
        key = f"{ns}/{n}"
        if key in net.world["services"]:
            return "svc", key, fq
    for o in net.of("ServiceEntry"):
        for h in o["spec"].get("hosts", []):
            if host_matches(h, host) or host_matches(h, fq):
                return "se", o, host
    return None, None, fq


def sidecar_visible(net: Net, src: dict, fq: str, svc_key: str | None) -> bool:
    for o in net.of("Sidecar"):
        if o["metadata"]["namespace"] != src["ns"]:
            continue
        sel = ((o["spec"].get("workloadSelector") or {}).get("labels"))
        if sel and not src["labels"].items() >= sel.items():
            continue
        eg = o["spec"].get("egress")
        if eg is None:
            continue
        pats = [h for e in eg for h in e.get("hosts", [])]
        for p in pats:
            ns_p, _, hp = p.partition("/")
            ns_p = src["ns"] if ns_p == "." else ns_p
            tgt_ns = svc_key.split("/")[0] if svc_key else None
            if (ns_p in ("*", tgt_ns)) and (hp == "*" or host_matches(hp, fq) or (svc_key and hp == svc_key.split("/")[1])):
                return True
            if svc_key is None and ns_p in ("*", ROOT_NS) and (hp == "*" or host_matches(hp, fq)):
                return True
        return False
    return True


def find_dr(net: Net, target_fq: str, src_ns: str, svc_ns: str | None):
    cands = [o for o in net.of("DestinationRule") if fqdn(o["spec"].get("host", ""), o["metadata"]["namespace"]) == target_fq]
    for ns in (src_ns, svc_ns, ROOT_NS):
        for o in cands:
            if o["metadata"]["namespace"] == ns:
                return o
    return None


def _str_match(m: dict | None, val: str | None, ignore_case: bool = False) -> bool:
    if m is None:
        return True
    if val is None:
        return False
    v = val.lower() if ignore_case else val
    for k, pat in m.items():
        p = str(pat).lower() if ignore_case else str(pat)
        if k == "exact":
            return v == p
        if k == "prefix":
            return v.startswith(p)
        if k == "regex":
            return re.fullmatch(p, val) is not None
    return True


def _match_ok(m: dict, src: dict | None, path: str, method: str, headers: dict, port: int, gateway_key: str | None) -> bool:
    if m.get("uri") and not _str_match(m["uri"], path, bool(m.get("ignoreUriCase"))):
        return False
    if m.get("method") and not _str_match(m["method"], method):
        return False
    for k, hm in (m.get("headers") or {}).items():
        if not _str_match(hm, headers.get(k.lower())):
            return False
    for k, hm in (m.get("withoutHeaders") or {}).items():
        if _str_match(hm, headers.get(k.lower())):
            return False
    if m.get("port") and int(m["port"]) != port:
        return False
    if m.get("sourceLabels") and not (src and src["labels"].items() >= m["sourceLabels"].items()):
        return False
    if m.get("sourceNamespace") and not (src and src["ns"] == m["sourceNamespace"]):
        return False
    if m.get("gateways") and (gateway_key not in m["gateways"] and not (gateway_key is None and "mesh" in m["gateways"])):
        return False
    return True


def pick_route(net: Net, src: dict | None, host: str, fq: str, src_ns: str, path: str, method: str, headers: dict, port: int,
               gateway_key: str | None):
    """-> ('route', httpRoute|None, vs) | ('nr', None, None). httpRoute None = no VirtualService: default route."""
    vss = []
    for o in net.of("VirtualService"):
        gws = [g if (g == "mesh" or "/" in g) else f"{o['metadata']['namespace']}/{g}" for g in (o["spec"].get("gateways") or ["mesh"])]
        if gateway_key is None and "mesh" not in gws:
            continue
        if gateway_key is not None and gateway_key not in gws:
            continue
        if gateway_key is None:
            exp = o["spec"].get("exportTo")
            if exp and "*" not in exp and o["metadata"]["namespace"] != src_ns and "." not in exp:
                continue
        if any(host_matches(fqdn(h, o["metadata"]["namespace"]) if gateway_key is None else h, fq if gateway_key is None else host)
               or host_matches(h, host) for h in o["spec"].get("hosts", [])):
            vss.append(o)
    if not vss:
        return "route", None, None
    vss.sort(key=lambda o: (o["metadata"]["namespace"] != src_ns, o["metadata"]["name"]))
    vs = vss[0]
    for h in vs["spec"].get("http") or []:
        ms = h.get("match")
        if not ms or any(_match_ok(m, src, path, method, headers, port, gateway_key) for m in ms):
            return "route", h, vs
    return "nr", None, vs


def effective_pa(net: Net, pod: dict, port: int) -> str:
    best, rank = "PERMISSIVE", -1
    for o in net.of("PeerAuthentication"):
        ns, spec = o["metadata"]["namespace"], o["spec"]
        sel = (spec.get("selector") or {}).get("matchLabels")
        mode = (spec.get("mtls") or {}).get("mode", "UNSET")
        if sel:
            if ns != pod["ns"] or not pod["labels"].items() >= sel.items():
                continue
            plm = (spec.get("portLevelMtls") or {}).get(str(port)) or (spec.get("portLevelMtls") or {}).get(port)
            if plm and plm.get("mode") not in (None, "UNSET"):
                mode = plm["mode"]
            r = 3
        elif ns == pod["ns"]:
            r = 2
        elif ns == ROOT_NS:
            r = 1
        else:
            continue
        if mode == "UNSET":
            continue
        if r > rank:
            best, rank = mode, r
    return best


def _list_match(vals: list | None, v: str | None, neg: list | None = None) -> bool:
    if vals and not any(_glob(p, v) for p in vals):
        return False
    return not (neg and any(_glob(p, v) for p in neg) and v is not None)


def _glob(pat: str, v: str | None) -> bool:
    if v is None:
        return False
    if pat == "*":
        return True
    if pat.endswith("*"):
        return v.startswith(pat[:-1])
    if pat.startswith("*"):
        return v.endswith(pat[1:])
    return pat == v


def _rule_match(rule: dict, ident: dict | None, req: dict) -> bool:
    if rule.get("from"):
        ok = False
        for f in rule["from"]:
            s = f.get("source") or {}
            principal = ident["principal"] if ident else None
            ns = ident["ns"] if ident else None
            good = True
            if s.get("principals") and not any(_glob(p, principal) for p in s["principals"]):
                good = False
            if s.get("namespaces") and not any(_glob(p, ns) for p in s["namespaces"]):
                good = False
            if s.get("notPrincipals") and principal is not None and any(_glob(p, principal) for p in s["notPrincipals"]):
                good = False
            if s.get("notNamespaces") and ns is not None and any(_glob(p, ns) for p in s["notNamespaces"]):
                good = False
            if s.get("requestPrincipals"):
                rp = (req.get("auth") or {}).get("principal")
                if rp is None or not any(_glob(p, rp) for p in s["requestPrincipals"]):
                    good = False
            if s.get("notRequestPrincipals"):
                rp = (req.get("auth") or {}).get("principal")
                if rp is not None and any(_glob(p, rp) for p in s["notRequestPrincipals"]):
                    good = False
            if s.get("ipBlocks"):
                good = False
            ok = ok or good
        if not ok:
            return False
    if rule.get("to"):
        ok = False
        for t in rule["to"]:
            o = t.get("operation") or {}
            good = (_list_match(o.get("methods"), req["method"], o.get("notMethods")) and _list_match(o.get("paths"), req["path"], o.get("notPaths"))
                    and _list_match(o.get("ports"), str(req["port"]), o.get("notPorts")) and _list_match(o.get("hosts"), req["host"], o.get("notHosts")))
            ok = ok or good
        if not ok:
            return False
    for w in rule.get("when") or []:
        key = w.get("key", "")
        m = re.fullmatch(r"request\.headers\[(.+)\]", key)
        mc = re.fullmatch(r"request\.auth\.claims\[(.+)\]", key)
        if mc:
            cl = ((req.get("auth") or {}).get("claims") or {}).get(mc.group(1))
            val = cl if isinstance(cl, list) else (None if cl is None else [str(cl)])
            if w.get("values") and not (val and any(_glob(p, v) for p in w["values"] for v in val)):
                return False
            if w.get("notValues") and val and any(_glob(p, v) for p in w["notValues"] for v in val):
                return False
            continue
        val = req["headers"].get(m.group(1).lower()) if m else (ident["ns"] if key == "source.namespace" and ident else
                                                               ident["principal"] if key == "source.principal" and ident else
                                                               (req.get("auth") or {}).get("principal") if key == "request.auth.principal" else None)
        if w.get("values") and not any(_glob(p, val) for p in w["values"]):
            return False
        if w.get("notValues") and val is not None and any(_glob(p, val) for p in w["notValues"]):
            return False
    return True


def authz(net: Net, pod: dict, ident: dict | None, req: dict) -> tuple[bool, str]:
    pols = []
    for o in net.of("AuthorizationPolicy"):
        ns, spec = o["metadata"]["namespace"], o["spec"]
        if ns not in (pod["ns"], ROOT_NS):
            continue
        sel = (spec.get("selector") or {}).get("matchLabels")
        if sel and not (ns == pod["ns"] and pod["labels"].items() >= sel.items()):
            continue
        pols.append(o)
    deny = [o for o in pols if o["spec"].get("action") == "DENY"]
    allow = [o for o in pols if o["spec"].get("action", "ALLOW") == "ALLOW"]
    for o in deny:
        for i, r in enumerate(o["spec"].get("rules") or []):
            if _rule_match(r, ident, req):
                return False, f"rbac_access_denied_matched_policy[ns[{o['metadata']['namespace']}]-policy[{o['metadata']['name']}]-rule[{i}]]"
    if allow:
        for o in allow:
            for r in o["spec"].get("rules") or []:
                if _rule_match(r, ident, req):
                    return True, ""
        return False, "rbac_access_denied_matched_policy[none]"
    return True, ""


# ------------------------------------------------------------------------------------------------ JWT (RequestAuthentication)

def jwt_authenticate(net: Net, pod: dict, headers: dict) -> tuple[dict | None, dict | None]:
    """RequestAuthentication of the workload: -> (auth, rejection). A request WITHOUT a token passes authentication (it simply has no
    request principal); a token that does not verify is rejected with 401. `auth` is {principal, claims} for a valid token.
    Tokens are opaque strings of the lab (world['tokens']); the model never parses a real JWT."""
    rules = []
    for o in net.of("RequestAuthentication"):
        ns, spec = o["metadata"]["namespace"], o["spec"]
        if ns not in (pod["ns"], ROOT_NS):
            continue
        sel = (spec.get("selector") or {}).get("matchLabels")
        if sel and not (ns == pod["ns"] and pod["labels"].items() >= sel.items()):
            continue
        rules.extend(spec.get("jwtRules") or [])
    if not rules:
        return None, None
    raw = headers.get("authorization")
    if raw is None:
        return None, None
    tok = raw.split(None, 1)[1] if raw.lower().startswith("bearer ") and " " in raw else raw
    claims = (net.world.get("tokens") or {}).get(tok)
    if claims is None:
        return None, resp(401, "-", "Jwt verification fails", headers={"server": "envoy"}, notes=["the token is not a valid JWT for any configured issuer"])
    if claims.get("expired"):
        return None, resp(401, "-", "Jwt is expired", headers={"server": "envoy"}, notes=["the token's exp claim is in the past"])
    rule = next((r for r in rules if r.get("issuer") == claims.get("iss")), None)
    if rule is None:
        return None, resp(401, "-", "Jwt issuer is not configured", headers={"server": "envoy"},
                          notes=[f'no jwtRule has issuer "{claims.get("iss")}"'])
    auds = rule.get("audiences")
    if auds and not (set(auds) & set(claims.get("aud") or [])):
        return None, resp(401, "-", "Audiences in Jwt are not allowed", headers={"server": "envoy"},
                          notes=[f"token audience {claims.get('aud')} is not in the rule's audiences {auds}"])
    return {"principal": f"{claims['iss']}/{claims['sub']}", "claims": {k: v for k, v in claims.items() if k not in ("expired",)}}, None


# ------------------------------------------------------------------------------------------------ delivery

def deliver(net: Net, src: dict, ep: dict, svc_key: str, port: int, req: dict, mtls_explicit: str | None, depth: int) -> dict:
    """One attempt against one endpoint pod: transport (mTLS), server-side policy, application behaviour, downstream calls."""
    dest_sidecar = ep["sidecar"]
    src_sidecar = bool(src.get("sidecar"))
    mode = effective_pa(net, ep, port) if dest_sidecar else None
    if not src_sidecar or mtls_explicit == "DISABLE":
        mtls = False
    elif mtls_explicit == "ISTIO_MUTUAL":
        mtls = True
    else:
        mtls = dest_sidecar and mode != "DISABLE"
    if mtls and not dest_sidecar:
        return resp(503, "UF", BODY["UF"], latency=1, notes=["the DestinationRule forces ISTIO_MUTUAL but the destination pod has no sidecar to terminate it"])
    if dest_sidecar and mode == "STRICT" and not mtls:
        net.log(ep, f'"{req["method"]} {req["path"]} HTTP/1.1" 0 - plaintext connection rejected by PeerAuthentication mode STRICT')
        if src_sidecar:
            return resp(503, "UC", BODY["UC"], latency=1, mtls=False, notes=["the destination requires mTLS (STRICT) and this connection was plaintext"])
        return resp(0, "-", "", exit=56, latency=1, mtls=False, notes=["connection reset: destination is STRICT and the client has no sidecar"])
    if dest_sidecar and mode == "DISABLE" and mtls:
        return resp(503, "UC", BODY["UC"], latency=1, mtls=True)
    ident = {"principal": f"cluster.local/ns/{src['ns']}/sa/{src.get('sa', 'default')}", "ns": src["ns"]} if (mtls and dest_sidecar) else None
    if dest_sidecar:
        auth, rej = jwt_authenticate(net, ep, req.get("headers") or {})
        if rej is not None:
            net.log(ep, f'"{req["method"]} {req["path"]} HTTP/1.1" 401 - jwt_authn_denied')
            rej["pod"], rej["mtls"] = ep["name"], mtls
            return rej
        req = {**req, "auth": auth}
        ok, detail = authz(net, ep, ident, {**req, "port": port})
        if not ok:
            net.log(ep, f'"{req["method"]} {req["path"]} HTTP/1.1" 403 - {detail}')
            return resp(403, "-", "RBAC: access denied", latency=1, mtls=mtls, pod=ep["name"], headers={"server": "envoy"},
                        notes=[detail])
    # application
    dep = net.world["deploys"][f"{ep['ns']}/{ep['deploy']}"]
    beh = dep.get("behavior") or {}
    k = net.pod_reqs[ep["name"]] = net.pod_reqs.get(ep["name"], 0) + 1
    net.hits[ep["deploy"]] = net.hits.get(ep["deploy"], 0) + 1
    ver = ep["labels"].get("version", "")
    net.hits[f"{ep['deploy']}/{ver}"] = net.hits.get(f"{ep['deploy']}/{ver}", 0) + 1
    lat = int(beh.get("latency_ms", 20))
    hdr = {"server": "istio-envoy" if dest_sidecar else "gunicorn", "x-app-pod": ep["name"]}
    if dest_sidecar:
        hdr["x-envoy-upstream-service-time"] = str(lat)
    serves = beh.get("serves")
    if serves and not any(req["path"].startswith(sp) for sp in serves):
        return resp(404, "-", "404 page not found", latency=lat, version=ver, pod=ep["name"], mtls=mtls, headers=hdr,
                    notes=[f'the application serves {serves} and was asked for {req["path"]}'])
    bad = ep["idx"] in (beh.get("bad_idx") or [])
    every = beh.get("fail_every", 0)
    if bad or (every and k % every == 0) or k in (beh.get("fail_at") or []):
        return resp(503, "-", "service unavailable", latency=lat, version=ver, pod=ep["name"], mtls=mtls, headers=hdr)
    body = f'{{"service":"{ep["deploy"]}","version":"{ver}","pod":"{ep["name"]}"}}'
    total = lat
    for call in (dep.get("calls") or []) if depth < 3 else []:
        r = send_http(net, ep, call["host"], call.get("port", 80), call.get("path", "/"), "GET", {}, depth + 1)
        total += r["latency"]
        if r["code"] >= 400 or r["code"] == 0:
            return resp(500, "-", f'downstream call to {call["host"]} failed: {r["code"]} {r["flags"]}', latency=total, version=ver, pod=ep["name"],
                        mtls=mtls, headers=hdr, notes=[f'downstream {call["host"]}: {r["code"]} {r["flags"]}'])
    return resp(200, "-", body, latency=total, version=ver, pod=ep["name"], mtls=mtls, headers=hdr)


def _cluster_local_nxdomain(net: Net, host: str, src_ns: str) -> bool:
    """A name that can only be a cluster Service (single label, name.<namespace>, *.svc, *.svc.cluster.local) but is not one does not resolve in DNS.
    A ServiceEntry host is not a DNS name for the application, so it keeps working through the proxy; external names are not affected."""
    parts = host.split(".")
    nss = set(net.cl["ns_labels"]) if "ns_labels" in net.cl else set()
    if len(parts) == 1:
        return True
    if len(parts) == 2 and parts[1] in nss:
        return True
    return host.endswith(".svc.cluster.local") or (len(parts) == 3 and parts[2] == "svc")


def _mirror(net: Net, src: dict, hroute: dict | None, vs: dict | None, path: str, method: str, headers: dict, host: str, depth: int) -> None:
    """Shadow traffic: a fire-and-forget copy to the mirror destination; its response is discarded and it never affects the caller."""
    if not hroute or not vs:
        return
    m = hroute.get("mirror") or next(iter(hroute.get("mirrors") or []), None)
    m = (m.get("destination") if isinstance(m, dict) and "destination" in m else m)
    if not m or not m.get("host"):
        return
    pct = (hroute.get("mirrorPercentage") or {}).get("value", hroute.get("mirrorPercent", 100))
    if (net.seq % 100) >= float(pct):
        return
    tfq = fqdn(m["host"], vs["metadata"]["namespace"])
    tkind, ttgt, _ = resolve(net, tfq, src["ns"])
    if tkind != "svc":
        return
    pods = net.pods_of(ttgt)
    if m.get("subset"):
        dr = find_dr(net, tfq, src["ns"], ttgt.split("/")[0])
        sub = next((s for s in (dr["spec"].get("subsets") or []) if s.get("name") == m["subset"]), None) if dr else None
        if sub is None:
            return
        pods = [p for p in pods if p["labels"].items() >= (sub.get("labels") or {}).items()]
    if not pods:
        return
    ep = pods[net.seq % len(pods)]
    svc = net.world["services"][ttgt]
    dport = svc["ports"][0].get("target", svc["ports"][0]["port"])
    before = dict(net.hits)
    deliver(net, src, ep, ttgt, dport, {"method": method, "path": path, "host": host + "-shadow", "headers": headers}, None, 3)
    key = f"{ep['deploy']}/{ep['labels'].get('version', '')}"
    net.hits = before                     # shadow deliveries are counted apart from user-visible deliveries
    net.mirrored[ep["deploy"]] = net.mirrored.get(ep["deploy"], 0) + 1
    net.mirrored[key] = net.mirrored.get(key, 0) + 1


def send_http(net: Net, src: dict, host: str, port: int, path: str, method: str, headers: dict, depth: int = 0, gateway: dict | None = None) -> dict:
    """A request from `src` (pod dict) or via an ingress gateway. Returns resp()."""
    net.seq += 1
    seq = net.seq
    kind, tgt, fq = resolve(net, host.split(":")[0], src["ns"])
    src_sidecar = bool(src.get("sidecar"))
    gateway_key = gateway["key"] if gateway else None
    if gateway:
        kind, tgt, fq = "gw", None, host.split(":")[0]
    if not src_sidecar and not gateway:
        # direct, no mesh: kube-proxy picks a pod of the Service; no VirtualService/DestinationRule apply
        if kind != "svc":
            if kind is None and _cluster_local_nxdomain(net, host.split(":")[0], src["ns"]):
                return resp(0, "-", "", exit=6, notes=[f"could not resolve host {host}: no such Service in the cluster (NXDOMAIN)"])
            if kind == "se" or "." in host:
                return resp(200, "-", "(external service, reached directly: no mesh in the path)")
            return resp(0, "-", "", exit=6, notes=[f"could not resolve host {host}"])
        pods = net.pods_of(tgt)
        if not pods:
            return resp(503, "-", "no endpoints", notes=["no pods back this Service"])
        net.rr[("direct", tgt)] = idx = net.rr.get(("direct", tgt), -1) + 1
        ep = pods[idx % len(pods)]
        svc = net.world["services"][tgt]
        if port not in [p["port"] for p in svc["ports"]]:
            return resp(0, "-", "", exit=7, notes=[f"port {port} is not exposed by Service {tgt}"])
        r = deliver(net, src, ep, tgt, [p for p in svc["ports"] if p["port"] == port][0].get("target", port), {"method": method, "path": path, "host": host, "headers": headers}, None, depth)
        return r
    # --- through a proxy (client sidecar or ingress gateway)
    svc_key = tgt if kind == "svc" else None
    if not gateway and not sidecar_visible(net, src, fq, svc_key):
        kind, svc_key = None, None
    if kind is None and tgt is None and not gateway and _cluster_local_nxdomain(net, host.split(":")[0], src["ns"]):
        return resp(0, "-", "", exit=6, notes=[f"could not resolve host {host}: no such Service in the cluster (NXDOMAIN)"])
    if kind is None:
        if net.mode == "REGISTRY_ONLY" and not gateway:
            net.log(src, f'"{method} {path} HTTP/1.1" 502 - upstream_cluster=BlackHoleCluster {host}')
            return resp(502, "-", "", latency=1, notes=[f"{host} is not in the service registry and outboundTrafficPolicy is REGISTRY_ONLY: BlackHoleCluster"])
        if gateway:
            return resp(404, "NR", "", headers={"server": "istio-envoy"}, notes=["no route for this host"])
        return resp(200, "-", f"(passthrough to {host}: outboundTrafficPolicy ALLOW_ANY, no mesh policy applied)", latency=30)
    # route
    verdict, hroute, vs = pick_route(net, src, host.split(":")[0], fq, src["ns"], path, method, headers, port, gateway_key)
    if verdict == "nr":
        net.log(src, f'"{method} {path} HTTP/1.1" 404 NR route_not_found')
        return resp(404, "NR", "", headers={"server": "istio-envoy"}, notes=[f"VirtualService {vs['metadata']['name']} has no rule matching this request"])
    if gateway and vs is None:
        return resp(404, "NR", "", headers={"server": "istio-envoy"}, notes=["no VirtualService is bound to this gateway for that host"])
    if hroute is None:
        dests = [{"destination": {"host": fq, "port": {"number": port}}, "weight": 100}]
        retries, timeout, fault = None, None, None
    else:
        dests = hroute.get("route") or []
        retries, timeout, fault = hroute.get("retries"), hroute.get("timeout"), hroute.get("fault")
        if hroute.get("directResponse"):
            return resp(int(hroute["directResponse"].get("status", 200)), "-", str(hroute["directResponse"].get("body", {}).get("string", "")))
        rd = hroute.get("redirect")
        if rd:
            loc = f"http://{rd.get('authority') or host}{(':' + str(port)) if port not in (80, 443) and not rd.get('authority') else ''}{rd.get('uri') or path}"
            return resp(int(rd.get("redirectCode", 301)), "-", "", headers={"location": loc, "server": "istio-envoy"})
        rw = hroute.get("rewrite")
        if rw:
            if rw.get("uri") is not None:
                pre = next((m["uri"]["prefix"] for m in (hroute.get("match") or []) if (m.get("uri") or {}).get("prefix") is not None
                            and path.startswith(m["uri"]["prefix"])), None)
                ex = any((m.get("uri") or {}).get("exact") == path for m in (hroute.get("match") or []))
                if pre is not None:
                    rest = path[len(pre):]
                    path = str(rw["uri"]).rstrip("/") + ("/" + rest.lstrip("/") if rest else "") if str(rw["uri"]) != "/" else ("/" + rest.lstrip("/"))
                elif ex:
                    path = str(rw["uri"])
                else:
                    path = str(rw["uri"])
    # weighted choice
    ws = [(d, int(d.get("weight", 100 if len(dests) == 1 else 0))) for d in dests]
    u = _lowdisc(seq + 3) * sum(w for _, w in ws if w > 0)
    chosen = dests[0]
    acc = 0.0
    for d, w in ws:
        acc += w
        if u < acc:
            chosen = d
            break
    d = chosen["destination"]
    tfq = fqdn(d["host"], vs["metadata"]["namespace"]) if vs else fq
    subset = d.get("subset")
    tkind, ttgt, _ = resolve(net, tfq, src["ns"])
    if fault and fault.get("abort"):
        pct = float(((fault["abort"].get("percentage") or {}).get("value", 100)))
        if (seq % 100) < pct:
            return resp(int(fault["abort"].get("httpStatus", 503)), "FI", "fault filter abort", headers={"server": "istio-envoy"})
    extra_delay = 0
    if fault and fault.get("delay"):
        dpct = float(((fault["delay"].get("percentage") or {}).get("value", fault["delay"].get("percent", 100))))
        if (seq % 100) < dpct:
            extra_delay = int((dur_s(fault["delay"].get("fixedDelay"), 0) or 0) * 1000)   # injected before the router filter: not part of the route timeout
    if tkind == "se":
        return resp(200, "-", f'(external service {tfq} reached through the mesh)', latency=30, headers={"server": "istio-envoy"})
    if tkind != "svc":
        net.log(src, f'"{method} {path} HTTP/1.1" 503 NR cluster_not_found {tfq}')
        return resp(503, "NR", "", headers={"server": "istio-envoy"}, notes=[f"route destination {d['host']} is not a known service"])
    svc = net.world["services"][ttgt]
    sports = [p["port"] for p in svc["ports"]]
    dport = (d.get("port") or {}).get("number") or (port if port in sports else sports[0])
    if dport not in sports:
        return resp(503, "UF", BODY["UF"], notes=[f"port {dport} is not exposed by {ttgt}"])
    tport = [p for p in svc["ports"] if p["port"] == dport][0].get("target", dport)
    dr = find_dr(net, tfq, src["ns"], ttgt.split("/")[0])
    cluster = f"outbound|{dport}|{subset or ''}|{tfq}"
    pods = net.pods_of(ttgt)
    tls_mode, od, pool, lb = None, None, {}, None
    if dr:
        tp = dict(dr["spec"].get("trafficPolicy") or {})
        if subset:
            sub = next((s for s in dr["spec"].get("subsets", []) if s.get("name") == subset), None)
            if sub is None:
                net.log(src, f'"{method} {path} HTTP/1.1" 503 NR cluster_not_found {cluster}')
                return resp(503, "NR", "", headers={"server": "istio-envoy"}, latency=1,
                            notes=[f'subset "{subset}" is not defined in any DestinationRule for {tfq}: no cluster {cluster}'])
            pods = [p for p in pods if p["labels"].items() >= (sub.get("labels") or {}).items()]
            for k2, v2 in (sub.get("trafficPolicy") or {}).items():
                tp[k2] = v2
        tls_mode = (tp.get("tls") or {}).get("mode")
        od, pool, lb = tp.get("outlierDetection"), tp.get("connectionPool") or {}, tp.get("loadBalancer")
    elif subset:
        net.log(src, f'"{method} {path} HTTP/1.1" 503 NR cluster_not_found {cluster}')
        return resp(503, "NR", "", headers={"server": "istio-envoy"}, notes=[f'no DestinationRule defines subset "{subset}" for {tfq}: no cluster {cluster}'])
    if not pods:
        net.log(src, f'"{method} {path} HTTP/1.1" 503 UH no_healthy_upstream {cluster}')
        return resp(503, "UH", BODY["UH"], headers={"server": "istio-envoy"}, notes=[f"cluster {cluster} has no endpoints (no pod carries the subset labels)"])
    _mirror(net, src, hroute, vs, path, method, headers, host, depth)
    # retries / timeouts
    attempts = 1 + (int(retries.get("attempts", 2)) if retries else 2)
    retry_on = set(str((retries or {}).get("retryOn", "")).split(",")) - {""} if retries and retries.get("retryOn") else DEFAULT_RETRY_ON
    per_try = dur_s((retries or {}).get("perTryTimeout"))
    total_to = dur_s(timeout)
    thr = None
    if od is not None:
        thr = od.get("consecutive5xxErrors", od.get("consecutiveGatewayErrors", 5))
    cap = max(1, int((od or {}).get("maxEjectionPercent", 10) * len(pods) / 100)) if od is not None else 0
    spent, last = 0, None
    for a in range(attempts):
        live = [p for p in pods if p["name"] not in net.ejected]
        if not live:
            last = resp(503, "UH", BODY["UH"], headers={"server": "istio-envoy"}, latency=1,
                        notes=["every endpoint of the cluster is ejected by outlier detection"])
            net.log(src, f'"{method} {path} HTTP/1.1" 503 UH no_healthy_upstream {cluster}')
            break
        ck = (ttgt, subset)
        net.rr[ck] = i = net.rr.get(ck, -1) + 1
        ep = live[i % len(live)]
        ch = (lb or {}).get("consistentHash") if isinstance(lb, dict) else None
        if ch:
            key = headers.get(str(ch.get("httpHeaderName", "")).lower()) if ch.get("httpHeaderName") else (
                headers.get("cookie") if ch.get("httpCookie") else (src.get("name") if ch.get("useSourceIp") else None))
            if key is not None:
                import hashlib
                ep = live[int(hashlib.blake2b(str(key).encode(), digest_size=4).hexdigest(), 16) % len(live)]
        # connection pool overflow (concurrent burst, set by the caller on net.state)
        conc = net.state.get("_concurrent", 1)
        lim = None
        if pool:
            mc = (pool.get("tcp") or {}).get("maxConnections")
            pend = (pool.get("http") or {}).get("http1MaxPendingRequests")
            if mc is not None or pend is not None:
                lim = (mc if mc is not None else 2 ** 31) + (pend if pend is not None else 2 ** 31)
        if lim is not None and net.state.get("_slot", 0) >= lim:
            last = resp(503, "UO", BODY["UO"], headers={"server": "istio-envoy"}, latency=1,
                        notes=[f"connection pool overflow: {conc} concurrent requests exceed maxConnections + http1MaxPendingRequests = {lim}"])
            net.log(src, f'"{method} {path} HTTP/1.1" 503 UO upstream_reset_before_response_started{{overflow}} {cluster}')
            break
        r = deliver(net, src, ep, ttgt, tport, {"method": method, "path": path, "host": host, "headers": headers}, tls_mode, depth)
        lim_t = per_try if per_try is not None else (total_to if total_to is not None else None)
        if r["code"] and r["code"] < 500 or r["code"] == 0:
            pass
        if lim_t is not None and r["latency"] / 1000.0 > lim_t and r["code"] in (200, 500, 503):
            r = resp(504, "UT", BODY["UT"], headers={"server": "istio-envoy"}, latency=int(lim_t * 1000), pod=ep["name"],
                     notes=[f"upstream did not answer within {lim_t:g}s"])
        if extra_delay and r["code"] == 200:
            r["latency"] += extra_delay
            r["notes"] = (r.get("notes") or []) + [f"fault injection added {extra_delay} ms before the request was sent upstream"]
        spent += r["latency"]
        failed5 = r["code"] >= 500
        if od is not None and thr:
            if failed5 and r["flags"] in ("-", "UT"):
                net.consec[ep["name"]] = net.consec.get(ep["name"], 0) + 1
                if net.consec[ep["name"]] >= thr and len(net.ejected & {p["name"] for p in pods}) < cap:
                    net.ejected.add(ep["name"])
            else:
                net.consec[ep["name"]] = 0
        last = r
        retriable = ((r["code"] >= 500 and ("5xx" in retry_on or (r["code"] == 504 and "gateway-error" in retry_on) or
                                            (r["code"] in (502, 503, 504) and "gateway-error" in retry_on)))
                     or (r["flags"] in ("UC", "UF") and ({"connect-failure", "reset", "5xx"} & retry_on))
                     or (r["flags"] == "UT" and "5xx" in retry_on))
        net.log(src, f'"{method} {path} HTTP/1.1" {r["code"]} {r["flags"]} {DETAIL.get(r["flags"], "-")} {cluster} {ep["name"]}')
        if not retriable or a == attempts - 1:
            if a > 0:
                r["notes"] = (r.get("notes") or []) + [f"{a} retries were made"]
            break
        if total_to is not None and spent / 1000.0 >= total_to:
            last = resp(504, "UT", BODY["UT"], headers={"server": "istio-envoy"}, latency=int(total_to * 1000), notes=["route timeout reached"])
            break
    if last is None:
        last = resp(503, "UH", BODY["UH"])
    if total_to is not None and (last["latency"] - extra_delay) / 1000.0 > total_to and last["code"] == 200:
        last = resp(504, "UT", BODY["UT"], headers={"server": "istio-envoy"}, latency=int(total_to * 1000), notes=[f"route timeout {total_to:g}s shorter than the backend"])
    last["headers"] = {**last.get("headers", {}), "server": "istio-envoy"} if last["flags"] != "-" or last["code"] == 200 else last.get("headers", {})
    return last
