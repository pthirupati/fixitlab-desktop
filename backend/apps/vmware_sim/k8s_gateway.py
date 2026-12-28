"""Gateway API (gateway.networking.k8s.io/v1): GatewayClass, Gateway and HTTPRoute with the status conditions a
controller writes, and routing through the lab's edge address. Modelled: HTTP and HTTPS listeners, allowedRoutes
namespaces, hostnames, path matches (PathPrefix, Exact) and one Service backend per rule. Not modelled: header or
query matches, filters, traffic weights, ReferenceGrant (cross-namespace backends are refused) and other route types."""
from __future__ import annotations

from . import k8s_model as M

CONTROLLER = "fixitlab.local/gateway-controller"


def _cond(kind: str, good: bool, reason: str, message: str) -> dict:
    return {"type": kind, "status": "True" if good else "False", "reason": reason, "message": message}


def _class_ours(state: dict, gw: dict) -> bool:
    gc = M.get(state, "GatewayClass", "", (gw.get("spec") or {}).get("gatewayClassName", ""))
    return bool(gc and (gc.get("spec") or {}).get("controllerName") == CONTROLLER)


def _allows(state: dict, listener: dict, gw_ns: str, route_ns: str) -> bool:
    rule = ((listener.get("allowedRoutes") or {}).get("namespaces")) or {}
    come_from = rule.get("from", "Same")
    if come_from == "All":
        return True
    if come_from == "Selector":
        ns = M.get(state, "Namespace", "", route_ns)
        return bool(ns and M.sel_match(rule.get("selector") or {}, M.labels_of(ns)))
    return gw_ns == route_ns


def _attach(state: dict, route: dict, ref: dict) -> tuple[dict | None, dict]:
    """(gateway, Accepted condition) for one parentRef."""
    ns = M.ns_of(route)
    gw = M.get(state, "Gateway", ref.get("namespace") or ns, ref.get("name", ""))
    if gw is None or not _class_ours(state, gw):
        return None, _cond("Accepted", False, "NoMatchingParent", "no Gateway of this controller matches the parentRef")
    listeners = [l for l in gw["spec"].get("listeners") or [] if not ref.get("sectionName") or l.get("name") == ref["sectionName"]]
    if not listeners:
        return None, _cond("Accepted", False, "NoMatchingParent", "no listener has that sectionName")
    listeners = [l for l in listeners if _allows(state, l, M.ns_of(gw), ns)]
    if not listeners:
        return None, _cond("Accepted", False, "NotAllowedByListeners", f"no listener allows routes from namespace {ns}")
    wanted = route["spec"].get("hostnames") or []
    if wanted and not any(not l.get("hostname") or any(_hosts_overlap(l["hostname"], h) for h in wanted) for l in listeners):
        return None, _cond("Accepted", False, "NoMatchingListenerHostname", "no listener hostname matches the route hostnames")
    return gw, _cond("Accepted", True, "Accepted", "Route is accepted")


def _hosts_overlap(a: str, b: str) -> bool:
    for x, y in ((a, b), (b, a)):
        if x == y or (x.startswith("*.") and y.endswith(x[1:])):
            return True
    return False


def _resolved(state: dict, route: dict) -> dict:
    ns = M.ns_of(route)
    for rule in route["spec"].get("rules") or []:
        for be in rule.get("backendRefs") or []:
            if be.get("namespace") not in (None, ns):
                return _cond("ResolvedRefs", False, "RefNotPermitted", "cross-namespace backendRef needs a ReferenceGrant (not modelled)")
            if be.get("kind", "Service") != "Service":
                return _cond("ResolvedRefs", False, "InvalidKind", "only Service backends are supported")
            svc = M.get(state, "Service", ns, be.get("name", ""))
            if svc is None:
                return _cond("ResolvedRefs", False, "BackendNotFound", f'service "{be.get("name")}" not found')
            if not any(int(p.get("port", 0)) == int(be.get("port") or 0) for p in svc["spec"].get("ports") or []):
                return _cond("ResolvedRefs", False, "BackendNotFound", f'service "{be.get("name")}" has no port {be.get("port")}')
    return _cond("ResolvedRefs", True, "ResolvedRefs", "All references are resolved")


def sync(state: dict, address: str | None) -> None:
    for gc in M.listing(state, "GatewayClass"):
        if (gc.get("spec") or {}).get("controllerName") == CONTROLLER:
            gc["status"] = {"conditions": [_cond("Accepted", True, "Accepted", "GatewayClass is accepted")]}
    attached: dict[str, int] = {}
    for route in M.listing(state, "HTTPRoute"):
        parents = []
        for ref in route["spec"].get("parentRefs") or []:
            gw, accepted = _attach(state, route, ref)
            if gw is not None:
                key = f"{M.ns_of(gw)}/{M.name_of(gw)}"
                attached[key] = attached.get(key, 0) + 1
            parents.append({"parentRef": ref, "controllerName": CONTROLLER, "conditions": [accepted, _resolved(state, route)]})
        route["status"] = {"parents": parents}
    for gw in M.listing(state, "Gateway"):
        if not _class_ours(state, gw):
            gw["status"] = {}
            continue
        count = attached.get(f"{M.ns_of(gw)}/{M.name_of(gw)}", 0)
        gw["status"] = {"addresses": [{"type": "IPAddress", "value": address}] if address else [],
                        "conditions": [_cond("Accepted", True, "Accepted", "Gateway is accepted"),
                                       _cond("Programmed", bool(address), "Programmed" if address else "AddressNotAssigned",
                                             "Gateway is programmed" if address else "waiting for an address")],
                        "listeners": [{"name": l.get("name"), "attachedRoutes": count} for l in gw["spec"].get("listeners") or []]}


def routes(state: dict):
    """Accepted HTTPRoute rules as (owner, rule, path entry) in the shape the Ingress router matches on."""
    for route in M.listing(state, "HTTPRoute"):
        if not any(_attach(state, route, ref)[0] is not None for ref in route["spec"].get("parentRefs") or []):
            continue
        for rule in route["spec"].get("rules") or []:
            backends = rule.get("backendRefs") or []
            if not backends or _resolved(state, route)["status"] != "True":
                continue
            backend = {"service": {"name": backends[0].get("name"), "port": {"number": backends[0].get("port")}}}
            for match in rule.get("matches") or [{}]:
                path = match.get("path") or {}
                entry = {"path": path.get("value", "/"), "pathType": "Exact" if path.get("type") == "Exact" else "Prefix", "backend": backend}
                for host in route["spec"].get("hostnames") or [None]:
                    yield route, {"host": host}, entry
