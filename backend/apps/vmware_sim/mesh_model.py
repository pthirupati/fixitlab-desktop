"""Istio-like service-mesh object model: strict schemas, admission-style validation, and an `istioctl analyze` subset.

This is a MODEL of Istio semantics for training (field names and enums follow istio.io/latest/docs/reference/config/networking
and /security; analyzer codes follow istio.io/latest/docs/reference/config/analysis). It is not Istio and not Envoy.
"""

from __future__ import annotations

import re
from typing import Any

from .cfglab import YamlError, load_yaml_docs, parse_duration

NET = ("networking.istio.io/v1", "networking.istio.io/v1beta1", "networking.istio.io/v1alpha3")
SEC = ("security.istio.io/v1", "security.istio.io/v1beta1")
KINDS = {"VirtualService": NET, "DestinationRule": NET, "Gateway": NET, "ServiceEntry": NET, "Sidecar": NET,
         "PeerAuthentication": SEC, "AuthorizationPolicy": SEC, "RequestAuthentication": SEC}
ALIASES = {"vs": "VirtualService", "virtualservice": "VirtualService", "virtualservices": "VirtualService",
           "dr": "DestinationRule", "destinationrule": "DestinationRule", "destinationrules": "DestinationRule",
           "gw": "Gateway", "gateway": "Gateway", "gateways": "Gateway", "se": "ServiceEntry", "serviceentry": "ServiceEntry",
           "serviceentries": "ServiceEntry", "sidecar": "Sidecar", "sidecars": "Sidecar", "pa": "PeerAuthentication",
           "peerauthentication": "PeerAuthentication", "peerauthentications": "PeerAuthentication",
           "authorizationpolicy": "AuthorizationPolicy", "authorizationpolicies": "AuthorizationPolicy",
           "requestauthentication": "RequestAuthentication", "requestauthentications": "RequestAuthentication"}
SHORT = {"VirtualService": "virtualservice.networking.istio.io", "DestinationRule": "destinationrule.networking.istio.io",
         "Gateway": "gateway.networking.istio.io", "ServiceEntry": "serviceentry.networking.istio.io",
         "Sidecar": "sidecar.networking.istio.io", "PeerAuthentication": "peerauthentication.security.istio.io",
         "AuthorizationPolicy": "authorizationpolicy.security.istio.io", "RequestAuthentication": "requestauthentication.security.istio.io"}

_STR = {"exact": None, "prefix": None, "regex": None}
_PORT = {"number": None}
_DEST = {"host": None, "subset": None, "port": _PORT}
_RETRY = {"attempts": None, "perTryTimeout": None, "retryOn": None, "retryRemoteLocalities": None,
          "retryIgnorePreviousHosts": None, "backoff": None}
_MATCH = {"name": None, "uri": _STR, "scheme": _STR, "method": _STR, "authority": _STR, "headers": {"*": _STR}, "port": None,
          "sourceLabels": None, "gateways": None, "queryParams": {"*": _STR}, "ignoreUriCase": None, "withoutHeaders": {"*": _STR},
          "sourceNamespace": None, "statPrefix": None}
_HTTP = {"name": None, "match": [_MATCH], "route": [{"destination": _DEST, "weight": None, "headers": None}], "redirect": None,
         "rewrite": None, "timeout": None, "retries": _RETRY, "fault": {"delay": {"fixedDelay": None, "percentage": {"value": None}, "percent": None},
                                                                          "abort": {"httpStatus": None, "grpcStatus": None, "percentage": {"value": None}}},
         "mirror": _DEST, "mirrors": None, "mirrorPercentage": {"value": None}, "mirrorPercent": None, "corsPolicy": None, "headers": None,
         "delegate": None, "directResponse": None}
SCHEMAS: dict[str, dict] = {
    "VirtualService": {"hosts": None, "gateways": None, "http": [_HTTP], "tcp": None, "tls": None, "exportTo": None},
    "DestinationRule": {"host": None, "exportTo": None, "workloadSelector": None, "subsets": [{"name": None, "labels": None, "trafficPolicy": None}],
                        "trafficPolicy": {"loadBalancer": None,
                                          "connectionPool": {"tcp": {"maxConnections": None, "connectTimeout": None, "tcpKeepalive": None,
                                                                     "maxConnectionDuration": None},
                                                             "http": {"http1MaxPendingRequests": None, "http2MaxRequests": None,
                                                                      "maxRequestsPerConnection": None, "maxRetries": None, "idleTimeout": None,
                                                                      "h2UpgradePolicy": None, "useClientProtocol": None}},
                                          "outlierDetection": {"consecutiveGatewayErrors": None, "consecutive5xxErrors": None, "interval": None,
                                                               "baseEjectionTime": None, "maxEjectionPercent": None, "minHealthPercent": None,
                                                               "splitExternalLocalOriginErrors": None, "consecutiveLocalOriginFailures": None},
                                          "tls": {"mode": None, "clientCertificate": None, "privateKey": None, "caCertificates": None,
                                                  "credentialName": None, "sni": None, "subjectAltNames": None, "insecureSkipVerify": None},
                                          "portLevelSettings": None, "tunnel": None, "proxyProtocol": None}},
    "Gateway": {"selector": None, "servers": [{"port": {"number": None, "name": None, "protocol": None, "targetPort": None},
                                               "hosts": None, "tls": None, "bind": None, "name": None}]},
    "ServiceEntry": {"hosts": None, "addresses": None, "ports": [{"number": None, "name": None, "protocol": None, "targetPort": None}],
                     "location": None, "resolution": None, "endpoints": None, "workloadSelector": None, "exportTo": None,
                     "subjectAltNames": None},
    "Sidecar": {"workloadSelector": {"labels": None}, "ingress": None, "egress": [{"port": None, "bind": None, "captureMode": None, "hosts": None}],
                "outboundTrafficPolicy": {"mode": None, "egressProxy": None}},
    "PeerAuthentication": {"selector": {"matchLabels": None}, "mtls": {"mode": None}, "portLevelMtls": None},
    "AuthorizationPolicy": {"selector": {"matchLabels": None}, "targetRef": None, "action": None, "provider": None,
                            "rules": [{"from": [{"source": {"principals": None, "requestPrincipals": None, "namespaces": None, "ipBlocks": None,
                                                            "remoteIpBlocks": None, "notPrincipals": None, "notRequestPrincipals": None,
                                                            "notNamespaces": None, "notIpBlocks": None, "notRemoteIpBlocks": None}}],
                                       "to": [{"operation": {"hosts": None, "ports": None, "methods": None, "paths": None, "notHosts": None,
                                                             "notPorts": None, "notMethods": None, "notPaths": None}}],
                                       "when": [{"key": None, "values": None, "notValues": None}]}]},
    "RequestAuthentication": {"selector": {"matchLabels": None}, "targetRef": None,
                              "jwtRules": [{"issuer": None, "audiences": None, "jwksUri": None, "jwks": None, "forwardOriginalToken": None,
                                            "fromHeaders": None, "fromParams": None, "outputPayloadToHeader": None}]},
}
RETRY_ON = {"5xx", "gateway-error", "reset", "connect-failure", "retriable-4xx", "refused-stream", "retriable-status-codes", "cancelled",
            "deadline-exceeded", "internal", "resource-exhausted", "unavailable", "reset-before-request", "envoy-ratelimited"}
GW_PROTOCOLS = {"HTTP", "HTTPS", "GRPC", "HTTP2", "MONGO", "TCP", "TLS"}


def _strict(obj: Any, schema: Any, path: str, errs: list[str]) -> None:
    if isinstance(schema, list):
        if obj is None:
            return
        if not isinstance(obj, list):
            errs.append(f'unknown field "{path}": expected a list')
            return
        for i, o in enumerate(obj):
            _strict(o, schema[0], f"{path}[{i}]", errs)
        return
    if schema is None:
        return
    if not isinstance(obj, dict):
        if obj is not None:
            errs.append(f'unknown field "{path}": expected a map')
        return
    for k, v in obj.items():
        if "*" in schema:
            _strict(v, schema["*"], f"{path}.{k}", errs)
        elif k not in schema:
            errs.append(f'unknown field "{path}.{k}"')
        else:
            _strict(v, schema[k], f"{path}.{k}", errs)


def _dur(v: Any) -> float | None:
    try:
        return parse_duration(v)
    except ValueError:
        return None


def _semantic(kind: str, spec: dict, errs: list[str]) -> None:
    if kind == "VirtualService":
        if not spec.get("hosts"):
            errs.append("virtual service must have at least one host")
        for i, h in enumerate(spec.get("http") or []):
            routes = h.get("route") or []
            if not routes and not h.get("redirect") and not h.get("directResponse"):
                errs.append(f"http route {i}: must have a route, redirect or direct response")
            if len(routes) > 1 or any("weight" in r for r in routes):
                tot = sum(int(r.get("weight") or 0) for r in routes)
                if tot != 100:
                    errs.append(f"total destination weight = {tot} != 100")
            for r in routes:
                d = r.get("destination") or {}
                if not d.get("host"):
                    errs.append("destination host is required")
                if isinstance(r.get("weight"), int) and r["weight"] < 0:
                    errs.append("weight must be non-negative")
            rt = h.get("retries")
            if rt:
                if not isinstance(rt.get("attempts", 0), int) or rt.get("attempts", 0) < 0:
                    errs.append("retries.attempts must be a non-negative integer")
                if "perTryTimeout" in rt and (_dur(rt["perTryTimeout"]) is None or _dur(rt["perTryTimeout"]) <= 0):
                    errs.append(f"retries.perTryTimeout: invalid duration {rt['perTryTimeout']!r}")
                for c in str(rt.get("retryOn", "")).split(","):
                    if c.strip() and c.strip() not in RETRY_ON:
                        errs.append(f'retries.retryOn: invalid policy "{c.strip()}"')
            if "timeout" in h and (_dur(h["timeout"]) is None):
                errs.append(f"timeout: invalid duration {h['timeout']!r}")
    elif kind == "DestinationRule":
        if not spec.get("host"):
            errs.append("destination rule must have a valid host value")
        names = set()
        for s in spec.get("subsets") or []:
            if not s.get("name"):
                errs.append("subset must have a name")
            elif s["name"] in names:
                errs.append(f"duplicate subset {s['name']}")
            names.add(s.get("name"))
            if not s.get("labels") and "trafficPolicy" not in s:
                errs.append(f"subset {s.get('name')}: must have labels or a trafficPolicy")
        tp = spec.get("trafficPolicy") or {}
        od = tp.get("outlierDetection")
        if od is not None:
            for k in ("consecutive5xxErrors", "consecutiveGatewayErrors"):
                if k in od and (not isinstance(od[k], int) or od[k] < 0):
                    errs.append(f"outlier detection {k} must be a non-negative integer")
            for k in ("interval", "baseEjectionTime"):
                if k in od and (_dur(od[k]) is None or _dur(od[k]) <= 0):
                    errs.append(f"outlier detection {k}: invalid duration {od[k]!r}")
            if "maxEjectionPercent" in od and not (isinstance(od["maxEjectionPercent"], int) and 0 <= od["maxEjectionPercent"] <= 100):
                errs.append("outlier detection maxEjectionPercent must be in [0, 100]")
        tls = tp.get("tls")
        if tls and tls.get("mode") not in (None, "DISABLE", "SIMPLE", "MUTUAL", "ISTIO_MUTUAL"):
            errs.append(f"unknown tls mode {tls.get('mode')!r}")
        cp = tp.get("connectionPool") or {}
        for sect in ("tcp", "http"):
            for k, v in (cp.get(sect) or {}).items():
                if k.startswith(("max", "http")) and isinstance(v, int) and v < 0:
                    errs.append(f"connection pool {k} must be non-negative")
    elif kind == "Gateway":
        if not spec.get("servers"):
            errs.append("gateway must have at least one server")
        for s in spec.get("servers") or []:
            p = s.get("port") or {}
            if not isinstance(p.get("number"), int) or not p.get("name") or p.get("protocol") not in GW_PROTOCOLS:
                errs.append("server port needs a number, a name and a protocol (HTTP, HTTPS, GRPC, HTTP2, MONGO, TCP, TLS)")
            if not s.get("hosts"):
                errs.append("server config must contain at least one host")
            if p.get("protocol") == "HTTPS" and not (s.get("tls") or {}).get("mode"):
                errs.append("HTTPS server must have TLS settings")
    elif kind == "ServiceEntry":
        if not spec.get("hosts"):
            errs.append("service entry must have at least one host")
        if not spec.get("ports") and not spec.get("addresses"):
            errs.append("service entry must have at least one port")
        if spec.get("location") not in (None, "MESH_EXTERNAL", "MESH_INTERNAL"):
            errs.append(f"unknown location {spec.get('location')!r}")
        if spec.get("resolution") not in (None, "NONE", "STATIC", "DNS", "DNS_ROUND_ROBIN"):
            errs.append(f"unknown resolution {spec.get('resolution')!r}")
    elif kind == "PeerAuthentication":
        m = (spec.get("mtls") or {}).get("mode")
        if m not in (None, "UNSET", "DISABLE", "PERMISSIVE", "STRICT"):
            errs.append(f"unknown mtls mode {m!r}")
        for p, v in (spec.get("portLevelMtls") or {}).items():
            if not spec.get("selector"):
                errs.append("portLevelMtls requires a workload selector")
            if (v or {}).get("mode") not in ("UNSET", "DISABLE", "PERMISSIVE", "STRICT"):
                errs.append(f"portLevelMtls {p}: unknown mode")
    elif kind == "AuthorizationPolicy":
        if spec.get("action", "ALLOW") not in ("ALLOW", "DENY", "AUDIT", "CUSTOM"):
            errs.append(f"invalid action {spec.get('action')!r}")
        if spec.get("action") == "CUSTOM" and not spec.get("provider"):
            errs.append("CUSTOM action requires a provider")


def parse_manifests(text: str, default_ns: str = "default") -> tuple[list[dict], list[str]]:
    """Documents of a manifest file -> (objects, errors). Errors are per object, in kubectl's wording."""
    try:
        docs = load_yaml_docs(text)
    except YamlError as exc:
        return [], [f"error: error parsing manifest: {exc}"]
    objs, errs = [], []
    for d in docs:
        if not isinstance(d, dict):
            errs.append("error: manifest document is not a map")
            continue
        kind, api, meta = d.get("kind"), d.get("apiVersion"), d.get("metadata") or {}
        name = meta.get("name") if isinstance(meta, dict) else None
        if not kind or not api:
            errs.append("error: apiVersion and kind must be set in every document")
            continue
        if kind not in KINDS or api not in KINDS[kind]:
            errs.append(f'error: resource mapping not found for name: "{name}" namespace: "{(meta or {}).get("namespace", default_ns)}" '
                        f'from file: no matches for kind "{kind}" in version "{api}"\nensure CRDs are installed first')
            continue
        if not name:
            errs.append(f"error: {kind}: metadata.name is required")
            continue
        ns = meta.get("namespace") or default_ns
        spec = d.get("spec") or {}
        bad = sorted(set(d) - {"apiVersion", "kind", "metadata", "spec", "status"})
        e: list[str] = [f'unknown field "{k}"' for k in bad]
        _strict(spec, SCHEMAS[kind], "spec", e)
        if e:
            errs.append(f'Error from server (BadRequest): error when creating "{name}": {kind} in version "{api.split("/")[1]}" cannot be '
                        f'handled as a {kind}: strict decoding error: {", ".join(e)}')
            continue
        e = []
        _semantic(kind, spec, e)
        if e:
            errs.append(f'Error from server: error when creating "{name}": admission webhook "validation.istio.io" denied the request: '
                        f'configuration is invalid: {"; ".join(e)}')
            continue
        objs.append({"kind": kind, "apiVersion": api, "metadata": {"name": name, "namespace": ns, **{k: v for k, v in meta.items() if k not in ("name", "namespace")}},
                     "spec": spec})
    return objs, errs


def okey(o: dict) -> str:
    return f"{o['kind']}/{o['metadata']['namespace']}/{o['metadata']['name']}"


# ----------------------------------------------------------------------------------------------- name resolution

def fqdn(host: str, ns: str) -> str:
    """Expand a short host the way Istio does, relative to the namespace of the config that uses it."""
    if host.startswith("*") or "." in host and not host.endswith(tuple(f".{ns}" for ns in ())):
        pass
    parts = host.split(".")
    if len(parts) == 1:
        return f"{host}.{ns}.svc.cluster.local"
    if len(parts) == 2:
        return f"{host}.svc.cluster.local"
    if len(parts) == 3 and parts[2] == "svc":
        return f"{host}.cluster.local"
    return host


def host_matches(pattern: str, host: str) -> bool:
    if pattern == "*":
        return True
    if pattern.startswith("*."):
        return host.endswith(pattern[1:]) and host != pattern[2:]
    return pattern == host


# ----------------------------------------------------------------------------------------------- analyze

def analyze(state: dict, ns_filter: str | None = None) -> list[str]:
    """istioctl analyze subset over the APPLIED objects and the cluster (codes from istio.io analysis messages)."""
    objs = state["objs"]
    cl = state["cluster"]
    world = state["world"]
    out: list[tuple[str, str, str, str]] = []   # level, code, resource, message

    def svc_hosts():
        for k, s in world["services"].items():
            ns, n = k.split("/")
            yield f"{n}.{ns}.svc.cluster.local", k, s
    hosts = {h: (k, s) for h, k, s in svc_hosts()}
    se_hosts = {fqdn(h, o["metadata"]["namespace"]) if "." not in h else h for o in objs.values() if o["kind"] == "ServiceEntry"
                for h in o["spec"].get("hosts", [])}
    drs = [o for o in objs.values() if o["kind"] == "DestinationRule"]
    gws = {f"{o['metadata']['namespace']}/{o['metadata']['name']}": o for o in objs.values() if o["kind"] == "Gateway"}

    def pods_matching(svc_key, labels):
        return [p for dk, plist in cl["pods"].items() for p in plist if p["labels"].items() >= labels.items()
                and world["services"][svc_key]["selector"].items() <= p["labels"].items() and p["ns"] == svc_key.split("/")[0]]

    for o in objs.values():
        ns, name, kind = o["metadata"]["namespace"], o["metadata"]["name"], o["kind"]
        if ns_filter and ns != ns_filter:
            continue
        res = f"{kind} {name}.{ns}"
        spec = o["spec"]
        if kind == "VirtualService":
            for h in spec.get("http") or []:
                for r in h.get("route") or []:
                    d = r.get("destination") or {}
                    fh = fqdn(d.get("host", ""), ns)
                    if fh not in hosts and fh not in se_hosts and d.get("host") not in se_hosts:
                        out.append(("Error", "IST0101", res, f'Referenced host not found: "{d.get("host")}"'))
                        continue
                    if d.get("subset"):
                        dr = next((x for x in drs if fqdn(x["spec"].get("host", ""), x["metadata"]["namespace"]) == fh), None)
                        if not dr or d["subset"] not in [s.get("name") for s in dr["spec"].get("subsets") or []]:
                            out.append(("Error", "IST0101", res, f'Referenced host+subset in destinationrule not found: "{d.get("host")}+{d["subset"]}"'))
            for h in spec.get("http") or []:
                mr = h.get("mirror") or next(iter(h.get("mirrors") or []), None)
                mr = mr.get("destination") if isinstance(mr, dict) and "destination" in mr else mr
                if mr and mr.get("host"):
                    fh = fqdn(mr["host"], ns)
                    if fh not in hosts and fh not in se_hosts:
                        out.append(("Error", "IST0101", res, f'Referenced host not found: "{mr["host"]}" (mirror)'))
                    elif mr.get("subset"):
                        dr = next((x for x in drs if fqdn(x["spec"].get("host", ""), x["metadata"]["namespace"]) == fh), None)
                        if not dr or mr["subset"] not in [s.get("name") for s in dr["spec"].get("subsets") or []]:
                            out.append(("Error", "IST0101", res, f'Referenced host+subset in destinationrule not found: "{mr["host"]}+{mr["subset"]}" (mirror)'))
            seen_catchall = False
            for i, h in enumerate(spec.get("http") or []):
                if seen_catchall:
                    out.append(("Warning", "IST0130", res, f"VirtualService rule #{i} is unreachable: an earlier rule has no match conditions and takes all traffic"))
                if not h.get("match"):
                    seen_catchall = True
            for g in spec.get("gateways") or []:
                if g != "mesh":
                    key = g if "/" in g else f"{ns}/{g}"
                    gw = gws.get(key)
                    if not gw:
                        out.append(("Error", "IST0101", res, f'Referenced gateway not found: "{g}"'))
                    else:
                        ghosts = [h for s in gw["spec"].get("servers", []) for h in s.get("hosts", [])]
                        miss = [h for h in spec.get("hosts", []) if not any(host_matches(gh.split("/")[-1], h) or host_matches(h, gh.split("/")[-1]) for gh in ghosts)]
                        if miss:
                            out.append(("Error", "IST0132", res, f"one or more host {miss} defined in VirtualService {ns}/{name} not found in Gateway {key}."))
        elif kind == "DestinationRule":
            fh = fqdn(spec.get("host", ""), ns)
            if fh in hosts:
                for s in spec.get("subsets") or []:
                    if not pods_matching(hosts[fh][0], s.get("labels") or {}):
                        out.append(("Warning", "IST0173", res, f"This destination rule subset {s.get('name')} does not select any pods "
                                                                f"(labels {s.get('labels')})"))
        elif kind in ("PeerAuthentication", "AuthorizationPolicy", "RequestAuthentication"):
            sel = (spec.get("selector") or {}).get("matchLabels")
            if sel:
                allp = [p for pl in cl["pods"].values() for p in pl if p["ns"] == ns]
                if not any(p["labels"].items() >= sel.items() for p in allp):
                    out.append(("Warning", "IST0127", res, "No matching workloads for this resource with the following labels: " +
                                ",".join(f"{k}={v}" for k, v in sel.items())))
        elif kind == "Gateway":
            sel = spec.get("selector") or {}
            gwpods = [p for pl in cl["pods"].values() for p in pl if p["labels"].items() >= sel.items() and sel]
            if not gwpods:
                out.append(("Error", "IST0101", res, "Referenced selector not found: " + ",".join(f"{k}={v}" for k, v in sel.items())))
            else:
                ports = {pt["port"] for k, s in world["services"].items() if s["selector"].items() <= gwpods[0]["labels"].items() for pt in s["ports"]}
                for s in spec.get("servers", []):
                    pn = (s.get("port") or {}).get("number")
                    if ports and pn not in ports:
                        out.append(("Warning", "IST0162", res, f"The gateway port {pn} is not exposed by the gateway service (exposed: {sorted(ports)})"))
    for ns, labels in cl["ns_labels"].items():
        if ns_filter and ns != ns_filter:
            continue
        if ns in ("istio-system", "kube-system", "default"):
            continue
        has = labels.get("istio-injection") == "enabled" or "istio.io/rev" in labels
        if not has and labels.get("istio-injection") != "disabled":
            out.append(("Warning", "IST0102", f"Namespace {ns}", f"The namespace is not enabled for Istio injection. Run 'kubectl label namespace {ns} "
                                                               f"istio-injection=enabled' to enable it, or 'kubectl label namespace {ns} istio-injection=disabled' "
                                                               "to explicitly mark it as not needing injection."))
        elif has:
            for pl in cl["pods"].values():
                for p in pl:
                    if p["ns"] == ns and not p["sidecar"] and p.get("inject", True):
                        out.append(("Warning", "IST0103", f"Pod {p['name']}.{ns}", f"The pod {p['name']}.{ns} is missing its Istio proxy. "
                                                                              f"Run 'kubectl rollout restart deploy/{p['deploy']} -n {ns}' to restart it."))
    return [f"{lv} [{code}] ({res}) {msg}" for lv, code, res, msg in out]
