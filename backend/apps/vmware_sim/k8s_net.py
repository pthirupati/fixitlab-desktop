"""RBAC, NetworkPolicy, cluster DNS, Service routing and ingress for the graded Kubernetes model.

Everything is computed from live objects: `can_i` walks Roles and bindings, `allowed` evaluates NetworkPolicy rules the
way the spec defines them, and `http_request` follows a request from a client pod through DNS, the Service, ready
endpoints, NetworkPolicy on both ends and the listening port of the target container.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any
from urllib.parse import urlparse

from . import k8s_gateway
from . import k8s_model as M

# --------------------------------------------------------------------------- RBAC

CLUSTER_ADMINS = {"kubernetes-admin", "system:admin"}


def _subject_matches(subj: dict, user: str, user_ns: str | None) -> bool:
    kind, name = subj.get("kind"), subj.get("name")
    if kind == "User":
        return name == user
    if kind == "ServiceAccount":
        return user == f"system:serviceaccount:{subj.get('namespace', 'default')}:{name}"
    if kind == "Group":
        if user.startswith("system:serviceaccount:"):
            ns = user.split(":")[2]
            if name in ("system:serviceaccounts", f"system:serviceaccounts:{ns}"):
                return True
        return name == "system:authenticated"
    return False


def _rule_allows(rule: dict, verb: str, resource: str, group: str) -> bool:
    groups = rule.get("apiGroups") or []
    if "*" not in groups and group not in groups:
        return False
    verbs = rule.get("verbs") or []
    if "*" not in verbs and verb not in verbs:
        return False
    res = rule.get("resources") or []
    return "*" in res or resource in res or resource.split("/")[0] + "/*" in res


def group_of_resource(resource: str) -> str:
    kind = M.resolve_kind(resource.split("/")[0])
    return M.GROUP.get(kind, "") if kind else ""


def can_i(state: dict, user: str, verb: str, resource: str, ns: str = "") -> bool:
    if user in CLUSTER_ADMINS or user == "system:masters":
        return True
    group = group_of_resource(resource)
    for crb in M.listing(state, "ClusterRoleBinding"):
        if any(_subject_matches(s, user, None) for s in crb.get("subjects") or []):
            ref = crb.get("roleRef") or {}
            role = M.get(state, "ClusterRole", "", ref.get("name", "")) if ref.get("kind") == "ClusterRole" else None
            if role and any(_rule_allows(r, verb, resource, group) for r in role.get("rules") or []):
                return True
    if ns:
        for rb in M.listing(state, "RoleBinding", ns):
            if any(_subject_matches(s, user, ns) for s in rb.get("subjects") or []):
                ref = rb.get("roleRef") or {}
                if ref.get("kind") == "Role":
                    role = M.get(state, "Role", ns, ref.get("name", ""))
                else:
                    role = M.get(state, "ClusterRole", "", ref.get("name", ""))
                if role and any(_rule_allows(r, verb, resource, group) for r in role.get("rules") or []):
                    return True
    return False


# --------------------------------------------------------------------------- names and DNS

def resolve_service_name(state: dict, host: str, from_ns: str) -> dict | None:
    host = (host or "").strip().rstrip(".").lower()
    if not host:
        return None
    parts = host.split(".")
    if len(parts) == 1:
        return M.get(state, "Service", from_ns, parts[0])
    if len(parts) == 2:
        return M.get(state, "Service", parts[1], parts[0])
    if len(parts) >= 3 and parts[2] == "svc":
        return M.get(state, "Service", parts[1], parts[0])
    return None


def corefile(state: dict) -> str:
    cm = M.get(state, "ConfigMap", "kube-system", "coredns")
    return ((cm or {}).get("data") or {}).get("Corefile", "") if cm else ""


def corefile_zones(text: str) -> list[str]:
    m = re.search(r"^\s*kubernetes\s+([^{\n]+?)\s*(?:\{|$)", text, re.M)
    return m.group(1).split() if m else []


def corefile_upstreams(text: str) -> list[str]:
    m = re.search(r"^\s*forward\s+\.\s+([^{\n]+?)\s*(?:\{|$)", text, re.M)
    return m.group(1).split() if m else []


def cluster_dns_serving(state: dict) -> bool:
    """Does CoreDNS answer for cluster.local? (No ConfigMap at all means the stock configuration.)"""
    text = corefile(state)
    if not text:
        return True
    return "cluster.local" in corefile_zones(text)


def upstream_ok(state: dict) -> bool:
    text = corefile(state)
    if not text:
        return True
    ups = corefile_upstreams(text)
    good = set(state.get("upstreams_ok") or ["/etc/resolv.conf", "10.0.0.2", "10.0.0.3", "8.8.8.8", "1.1.1.1"])
    return bool(ups) and any(u in good for u in ups)


def resolve_pod_dns(state: dict, host: str, from_ns: str) -> dict | None:
    """`<pod-hostname>.<headless-service>[.<ns>[.svc[.cluster.local]]]` for a ready pod of a StatefulSet-style headless Service."""
    from . import k8s_ctl as C
    parts = (host or "").strip().rstrip(".").lower().split(".")
    if len(parts) < 2:
        return None
    ns = parts[2] if len(parts) >= 3 else from_ns
    pod_host, svc_name = parts[0], parts[1]
    svc = M.get(state, "Service", ns, svc_name)
    if svc is None or (svc["spec"] or {}).get("clusterIP") != "None":
        return None
    for p in M.listing(state, "Pod", ns):
        if p["spec"].get("hostname") == pod_host and p["spec"].get("subdomain") == svc_name and M.sel_match((svc["spec"] or {}).get("selector") or {}, M.labels_of(p)) \
                and C.pod_ready(p) and p["spec"].get("nodeName"):
            return p
    return None


def dns_lookup(state: dict, host: str, from_ns: str) -> tuple[str, list[str]] | None:
    """(canonical name, addresses) as cluster DNS answers it, or None for NXDOMAIN."""
    from . import k8s_ctl as C
    host = (host or "").strip().rstrip(".").lower()
    if not host:
        return None
    if cluster_dns_serving(state):
        pod = resolve_pod_dns(state, host, from_ns)
        if pod is not None:
            svc_name = pod["spec"].get("subdomain")
            return f"{pod['spec'].get('hostname')}.{svc_name}.{M.ns_of(pod)}.svc.cluster.local", [pod["metadata"].get("_ip", "")]
        svc = resolve_service_name(state, host, from_ns)
        if svc is not None:
            fq = f"{M.name_of(svc)}.{M.ns_of(svc)}.svc.cluster.local"
            ip = (svc["spec"] or {}).get("clusterIP", "")
            if ip == "None":
                ips = [e["ip"] for e in C.service_endpoints(state, svc) if e["ready"]]
                return (fq, ips) if ips else None
            if (svc["spec"] or {}).get("type") == "ExternalName":
                return fq, [(svc["spec"] or {}).get("externalName", "")]
            return fq, [ip]
    pub = (state.get("public_dns") or {}).get(host)
    if pub and upstream_ok(state):
        return host, [pub]
    if (state.get("external_dns") or {}).get(host) == "lb":
        return host, [(state.get("external_dns") or {}).get("_lb_ip", "203.0.113.50")]
    return None


def _kube_dns_pods(state: dict) -> list[dict]:
    from . import k8s_ctl as C
    return [p for p in M.listing(state, "Pod", "kube-system") if M.labels_of(p).get("k8s-app") == "kube-dns" and C.pod_ready(p)]


# --------------------------------------------------------------------------- NetworkPolicy

def _ns_labels(state: dict, ns: str) -> dict:
    o = M.get(state, "Namespace", "", ns)
    labels = dict(M.labels_of(o)) if o else {}
    labels.setdefault("kubernetes.io/metadata.name", ns)
    return labels


def _port_matches(rule_ports: list, port: int, proto: str, pod: dict | None) -> bool:
    if not rule_ports:
        return True
    for rp in rule_ports:
        if rp.get("protocol", "TCP") != proto:
            continue
        p = rp.get("port")
        end = rp.get("endPort")
        if p is None:
            return True
        if isinstance(p, str) and not p.isdigit():
            if pod is not None:
                for c in pod["spec"].get("containers") or []:
                    for cp in c.get("ports") or []:
                        if cp.get("name") == p and int(cp["containerPort"]) == port:
                            return True
            continue
        p = int(p)
        if (end is not None and p <= port <= int(end)) or p == port:
            return True
    return False


def _peer_matches(state: dict, peer: dict, policy_ns: str, other: dict | None, other_ip: str) -> bool:
    if "ipBlock" in peer:
        blk = peer["ipBlock"]
        try:
            ip = ipaddress.ip_address(other_ip)
            if ip not in ipaddress.ip_network(blk["cidr"], strict=False):
                return False
            for ex in blk.get("except") or []:
                if ip in ipaddress.ip_network(ex, strict=False):
                    return False
            return True
        except (ValueError, KeyError):
            return False
    if other is None:
        return False
    ns_sel, pod_sel = peer.get("namespaceSelector"), peer.get("podSelector")
    if ns_sel is None and pod_sel is None:
        return False
    if ns_sel is not None:
        if not M.sel_match(ns_sel, _ns_labels(state, M.ns_of(other))):
            return False
    else:
        if M.ns_of(other) != policy_ns:
            return False
    if pod_sel is not None and not M.sel_match(pod_sel, M.labels_of(other)):
        return False
    return True


def policies_selecting(state: dict, pod: dict, direction: str) -> list[dict]:
    out = []
    for pol in M.listing(state, "NetworkPolicy", M.ns_of(pod)):
        spec = pol["spec"]
        if direction not in (spec.get("policyTypes") or ["Ingress"]):
            continue
        if M.sel_match(spec.get("podSelector") or {}, M.labels_of(pod)):
            out.append(pol)
    return out


def allowed(state: dict, direction: str, pod: dict, other: dict | None, other_ip: str, port: int, proto: str = "TCP",
            target_pod: dict | None = None) -> tuple[bool, str]:
    """May `pod` send (Egress) to / receive (Ingress) from `other` on `port`? Returns (ok, deciding policy or '')."""
    pols = policies_selecting(state, pod, direction)
    if not pols:
        return True, ""
    key = "ingress" if direction == "Ingress" else "egress"
    peers_key = "from" if direction == "Ingress" else "to"
    port_pod = pod if direction == "Ingress" else target_pod
    for pol in pols:
        for rule in pol["spec"].get(key) or []:
            peers = rule.get(peers_key)
            if peers and not any(_peer_matches(state, pr, M.ns_of(pol), other, other_ip) for pr in peers):
                continue
            if not _port_matches(rule.get("ports") or [], port, proto, port_pod):
                continue
            return True, M.name_of(pols[0])
    return False, ", ".join(M.name_of(p) for p in pols)


# --------------------------------------------------------------------------- HTTP

def _result(ok: bool, status: int | None = None, body: str = "", err: str = "", errno: int = 0, trace: list | None = None) -> dict:
    return {"ok": ok, "status": status, "body": body, "error": err, "errno": errno, "trace": trace or []}


def _find_pod_by_ip(state: dict, ip: str) -> dict | None:
    for p in M.objs(state, "Pod").values():
        if p["metadata"].get("_ip") == ip:
            return p
    return None


def _image_def(state: dict, pod: dict) -> dict:
    for c in pod["spec"].get("containers") or []:
        _, _, d = M.lookup_image(state, c["image"])
        if d:
            return d
    return {}


def _serve(defn: dict, path: str, method: str = "GET") -> tuple[int, str]:
    eps = defn.get("endpoints") or {"/": 200}
    code = eps.get(path)
    if code is None and path.endswith("/") and path != "/":
        code = eps.get(path.rstrip("/"))
    if code is None:
        return 404, "404 page not found"
    body = (defn.get("bodies") or {}).get(path, "ok" if path != "/" else defn.get("banner", "ok"))
    return int(code), body


def _built_response(state: dict, pod: dict, defn: dict, path: str, method: str) -> dict | None:
    """The answer of an image the learner built (see k8s_build), from the files it was built with. None for the
    catalogue images, which keep their fixed contract."""
    if not defn.get("digest"):
        return None
    pinned = next((d for d in (pod["metadata"].get("_digests") or {}).values()
                   if d in (state.get("image_content") or {})), defn["digest"])
    content = (state.get("image_content") or {}).get(pinned) or {}
    if content.get("kind") == "code" and content.get("script"):
        from . import k8s_apprun
        return k8s_apprun.respond(state, pod, content, int(defn.get("listen", 0)), path, method)
    if content.get("kind") == "code":
        return _result(True, status=501, body="Not simulated: this simulator does not execute application code, so there is no "
                                              "response from your program. The image was built and the pod is scheduled from it.")
    if content.get("kind") != "static":
        return None
    if method not in ("GET", "HEAD"):
        return _result(True, status=405, body="<html><head><title>405 Not Allowed</title></head><body><h1>405 Not Allowed</h1></body></html>")
    files = content.get("files") or {}
    body = files.get(path + "index.html" if path.endswith("/") else path)
    if body is None and path == "/":
        body = defn.get("banner", "")
    if body is None:
        return _result(True, status=404, body="<html><head><title>404 Not Found</title></head><body><h1>404 Not Found</h1></body></html>")
    return _result(True, status=200, body="" if method == "HEAD" else body)


def pod_response(state: dict, pod: dict, port: int, path: str, method: str = "GET") -> dict:
    """What the container listening on `port` answers. No network policy: this is the last hop itself."""
    defn = _image_def(state, pod)
    if int(defn.get("listen", 0)) != int(port):
        return _result(False, err=f"Failed to connect to {M.name_of(pod)} port {port} after 3 ms: Couldn't connect to server", errno=7,
                       trace=[f"{M.name_of(pod)} is not listening on {port}"])
    if defn.get("workload") in ("serve", "registry", "vectordb", "collector"):
        from . import k8s_aiwork
        return k8s_aiwork.server_response(state, pod, path, method)
    built = _built_response(state, pod, defn, path, method)
    if built is not None:
        return built
    code, body = _serve(defn, path)
    return _result(True, status=code, body=body)


def _to_pod(state: dict, src: dict | None, src_ip: str, dst: dict, port: int, path: str, host_label: str, via_svc: dict | None = None,
            method: str = "GET") -> dict:
    """The last hop: NetworkPolicy on both ends, then the container actually listening."""
    from . import k8s_ctl as C
    if src is not None:
        ok, pol = allowed(state, "Egress", src, dst, dst["metadata"].get("_ip", ""), port, "TCP", target_pod=dst)
        if not ok:
            return _result(False, err=f"Failed to connect to {host_label} port {port} after 5001 ms: Timeout was reached", errno=28,
                           trace=[f"egress from {M.ns_of(src)}/{M.name_of(src)} denied by NetworkPolicy {pol}"])
    ok, pol = allowed(state, "Ingress", dst, src, src_ip, port, "TCP")
    if not ok:
        return _result(False, err=f"Failed to connect to {host_label} port {port} after 5001 ms: Timeout was reached", errno=28,
                       trace=[f"ingress to {M.ns_of(dst)}/{M.name_of(dst)} denied by NetworkPolicy {pol}"])
    defn = _image_def(state, dst)
    if not C.pod_ready(dst) and (dst.get("status") or {}).get("phase") != "Running":
        return _result(False, err=f"Failed to connect to {host_label} port {port} after 3 ms: Couldn't connect to server", errno=7)
    if int(defn.get("listen", 0)) != int(port):
        return _result(False, err=f"Failed to connect to {host_label} port {port} after 3 ms: Couldn't connect to server", errno=7,
                       trace=[f"{M.name_of(dst)} is not listening on {port}"])
    return pod_response(state, dst, port, path, method)


def service_route(state: dict, src: dict | None, src_ip: str, svc: dict, port: int, path: str, host_label: str,
                  method: str = "GET") -> dict:
    from . import k8s_ctl as C
    sp = next((p for p in svc["spec"].get("ports") or [] if int(p.get("port", 0)) == int(port)), None)
    if sp is None:
        return _result(False, err=f"Failed to connect to {host_label} port {port} after 3 ms: Couldn't connect to server", errno=7,
                       trace=[f"service {M.name_of(svc)} has no port {port}"])
    eps = [e for e in C.service_endpoints(state, svc) if e["ready"]]
    if not eps:
        return _result(False, err=f"Failed to connect to {host_label} port {port} after 3 ms: Couldn't connect to server", errno=7,
                       trace=[f"service {M.name_of(svc)} has no ready endpoints"])
    eps.sort(key=lambda e: M.name_of(e["pod"]) if e.get("pod") else e["ip"])
    target = None
    for e in eps:
        for ep_port in e["ports"]:
            if ep_port.get("servicePort") == sp.get("port"):
                target = (e, ep_port["port"])
                break
        if target:
            break
    if target is None:
        return _result(False, err=f"Failed to connect to {host_label} port {port} after 3 ms: Couldn't connect to server", errno=7)
    if target[0].get("external"):
        return _to_external(state, src, target[0]["ip"], target[1], path, host_label)
    return _to_pod(state, src, src_ip, target[0]["pod"], target[1], path, host_label, svc, method)


def _to_external(state: dict, src: dict | None, ip: str, port: int, path: str, host_label: str) -> dict:
    """A destination outside the cluster (a database VM, a SaaS API): egress NetworkPolicy, then what that host listens on."""
    if src is not None:
        ok, pol = allowed(state, "Egress", src, None, ip, port, "TCP")
        if not ok:
            return _result(False, err=f"Failed to connect to {host_label} port {port} after 5001 ms: Timeout was reached", errno=28,
                           trace=[f"egress from {M.ns_of(src)}/{M.name_of(src)} denied by NetworkPolicy {pol}"])
    host = (state.get("external_hosts") or {}).get(ip)
    if host is None:
        return _result(False, err=f"Failed to connect to {host_label} port {port} after 5001 ms: Timeout was reached", errno=28)
    if int(port) not in [int(x) for x in host.get("ports") or []]:
        return _result(False, err=f"Failed to connect to {host_label} port {port} after 3 ms: Couldn't connect to server", errno=7,
                       trace=[f"{ip} is not listening on {port}"])
    return _result(True, status=200, body=(host.get("bodies") or {}).get(path, host.get("banner", "ok")))


def dns_ok(state: dict, src: dict | None) -> tuple[bool, str]:
    dns_pods = _kube_dns_pods(state)
    if not dns_pods:
        return False, "no ready CoreDNS pod"
    if src is None:
        return True, ""
    for dp in dns_pods:
        ok, pol = allowed(state, "Egress", src, dp, dp["metadata"].get("_ip", ""), 53, "UDP", target_pod=dp)
        if ok:
            return True, ""
    ok, pol = allowed(state, "Egress", src, dns_pods[0], dns_pods[0]["metadata"].get("_ip", ""), 53, "UDP", target_pod=dns_pods[0])
    return False, f"egress to kube-dns on port 53 denied by NetworkPolicy {pol}"


def http_request(state: dict, src: dict | None, url: str, headers: dict | None = None, insecure: bool = False) -> dict:
    """One request from `src` through DNS, Services, NetworkPolicy and Ingress to whatever answers."""
    address = urlparse(url if "://" in url else "http://" + url)
    if not address.query or "_request" in state:
        return _http_request(state, src, url, headers, insecure)
    state["_request"] = {"query": address.query}
    try:
        return _http_request(state, src, url, headers, insecure)
    finally:
        state.pop("_request", None)


def _http_request(state: dict, src: dict | None, url: str, headers: dict | None, insecure: bool) -> dict:
    headers = {k.lower(): v for k, v in (headers or {}).items()}
    if "://" not in url:
        url = "http://" + url
    u = urlparse(url)
    host = u.hostname or ""
    scheme = u.scheme
    port = u.port or (443 if scheme == "https" else 80)
    path = u.path or "/"
    src_ip = (src or {}).get("metadata", {}).get("_ip", "") if src else ""
    src_ns = M.ns_of(src) if src else "default"
    label = host
    try:
        ipaddress.ip_address(host)
        is_ip = True
    except ValueError:
        is_ip = False
    if not is_ip:
        ok, why = dns_ok(state, src)
        svc = resolve_service_name(state, host, src_ns) if cluster_dns_serving(state) else None
        ext = (state.get("external_dns") or {}).get(host.lower())
        if not ok:
            return _result(False, err=f"Could not resolve host: {host}", errno=6, trace=[why])
        podhit = resolve_pod_dns(state, host, src_ns) if cluster_dns_serving(state) else None
        if podhit is not None:
            return _to_pod(state, src, src_ip, podhit, port, path, host)
        if svc is not None:
            return service_route(state, src, src_ip, svc, port, path, host)
        pub = (state.get("public_dns") or {}).get(host.lower())
        if pub and upstream_ok(state):
            return _to_external(state, src, pub, port, path, host)
        if ext:
            return ingress_request(state, src, src_ip, host, port, path, headers, scheme, insecure)
        return _result(False, err=f"Could not resolve host: {host}", errno=6)
    for svc in M.objs(state, "Service").values():
        if svc["spec"].get("clusterIP") == host:
            return service_route(state, src, src_ip, svc, port, path, host)
    pod = _find_pod_by_ip(state, host)
    if pod is not None:
        return _to_pod(state, src, src_ip, pod, port, path, host)
    lb = (state.get("external_dns") or {}).get("_lb_ip")
    if lb and host == lb:
        return ingress_request(state, src, src_ip, headers.get("host", host), port, path, headers, scheme, insecure)
    return _result(False, err=f"Failed to connect to {host} port {port} after 5001 ms: Timeout was reached", errno=28)


# --------------------------------------------------------------------------- ingress

def ingress_class_handled(state: dict, ing: dict) -> bool:
    name = (ing["spec"] or {}).get("ingressClassName")
    if name is None:
        name = (ing["metadata"].get("annotations") or {}).get("kubernetes.io/ingress.class")
    if name is None:
        for ic in M.objs(state, "IngressClass").values():
            if (ic["metadata"].get("annotations") or {}).get("ingressclass.kubernetes.io/is-default-class") == "true":
                name = M.name_of(ic)
        if name is None:
            return False
    ic = M.get(state, "IngressClass", "", name)
    return bool(ic and (ic.get("spec") or {}).get("controller") == "k8s.io/ingress-nginx")


def _host_matches(rule_host: str | None, req_host: str) -> bool:
    if not rule_host:
        return True
    rh, h = rule_host.lower(), req_host.lower().split(":")[0]
    if rh.startswith("*."):
        return h.endswith(rh[1:]) and h.count(".") == rh.count(".")
    return rh == h


def _path_matches(ptype: str, rule_path: str, req: str) -> bool:
    if ptype == "Exact":
        return rule_path == req
    rp = rule_path.rstrip("/") or "/"
    if rp == "/":
        return True
    r = req.rstrip("/") or "/"
    return r == rp or r.startswith(rp + "/")


def ingress_route(state: dict, host: str, path: str) -> tuple[dict | None, dict | None, dict | None]:
    """(ingress, path entry, rule) with the best match, honouring pathType and only the ingresses the controller owns."""
    best = None
    for ing in M.listing(state, "Ingress"):
        if not ingress_class_handled(state, ing):
            continue
        for rule in (ing["spec"].get("rules") or []):
            if not _host_matches(rule.get("host"), host):
                continue
            for p in ((rule.get("http") or {}).get("paths") or []):
                pt = p.get("pathType", "Prefix")
                if not _path_matches(pt, p.get("path", "/"), path):
                    continue
                rank = (len((p.get("path") or "/").rstrip("/")), 1 if pt == "Exact" else 0)
                if best is None or rank > best[0]:
                    best = (rank, ing, p, rule)
    if best is None:
        for route, rule, p in k8s_gateway.routes(state):
            if _host_matches(rule.get("host"), host) and _path_matches(p["pathType"], p["path"], path):
                rank = (len(p["path"].rstrip("/")), 1 if p["pathType"] == "Exact" else 0)
                if best is None or rank > best[0]:
                    best = (rank, route, p, rule)
    if best is None:
        return None, None, None
    return best[1], best[2], best[3]


def _cert_fields(text: str) -> dict:
    out = {}
    for line in (text or "").splitlines():
        k, _, v = line.partition(":")
        if v:
            out[k.strip().lower()] = v.strip()
    return out


def _name_covers(pattern: str, host: str) -> bool:
    pattern, host = pattern.lower(), host.lower()
    if pattern.startswith("*."):
        return host.endswith(pattern[1:]) and host.count(".") == pattern.count(".")
    return pattern == host


def serving_cert(state: dict, host: str) -> dict:
    """The certificate the ingress controller presents for `host`: {subject, issuer, start, expire, names, secret, fake, error}."""
    from . import k8s_api as A
    host = host.lower().split(":")[0]
    fake = {"subject": "O=Acme Co, CN=Kubernetes Ingress Controller Fake Certificate", "issuer": "O=Acme Co, CN=Kubernetes Ingress Controller Fake Certificate",
            "start": "2026-01-01", "expire": "2027-01-01", "names": ["ingress.local"], "secret": "", "fake": True,
            "error": "SSL certificate problem: self-signed certificate"}
    for ing in M.listing(state, "Ingress"):
        if not ingress_class_handled(state, ing):
            continue
        for t in ing["spec"].get("tls") or []:
            if not any(_name_covers(h, host) for h in t.get("hosts") or []):
                continue
            sec = M.get(state, "Secret", M.ns_of(ing), t.get("secretName", ""))
            if sec is None or sec.get("type") != "kubernetes.io/tls" or "tls.crt" not in (sec.get("data") or {}):
                return fake
            f = _cert_fields(M.unb64(sec["data"]["tls.crt"]))
            cn = f.get("subject", "")
            names = [x.strip() for x in f.get("san", "").split(",") if x.strip()] or [cn.replace("CN=", "")]
            cert = {"subject": cn, "issuer": f.get("issuer", "CN=Lab Issuing CA"), "start": f.get("notbefore", "2026-01-01"), "expire": f.get("notafter", ""),
                    "names": names, "secret": t.get("secretName"), "fake": False, "error": None}
            today = A.iso(int(state.get("clock", 0)))[:10]
            if not cert["expire"] or not f.get("subject"):
                cert["error"] = "SSL certificate problem: unable to get local issuer certificate"
            elif cert["expire"] < today:
                cert["error"] = "SSL certificate problem: certificate has expired"
            elif not any(_name_covers(n, host) for n in names):
                cert["error"] = f"SSL: no alternative certificate subject name matches target host name '{host}'"
            return cert
    return fake


def ingress_request(state: dict, src: dict | None, src_ip: str, host: str, port: int, path: str, headers: dict, scheme: str = "http", insecure: bool = False,
                    method: str = "GET") -> dict:
    from . import k8s_ctl as C
    req_host = headers.get("host", host)
    if scheme == "https":
        cert = serving_cert(state, req_host)
        if cert.get("error") and not insecure:
            res = _result(False, err=cert["error"], errno=60, trace=[f"ingress controller presented {cert['subject']}"])
            res["tls"] = cert
            return res
        tls_info = cert
    else:
        tls_info = None
    if scheme == "http":
        ing0, _e, _r = ingress_route(state, req_host, path)
        if ing0 is not None and (ing0["metadata"].get("annotations") or {}).get("nginx.ingress.kubernetes.io/ssl-redirect") != "false" and any(
                any(_name_covers(h, req_host.split(":")[0]) for h in (t.get("hosts") or [])) for t in ing0["spec"].get("tls") or []):
            return _result(True, status=308, body="<html>308 Permanent Redirect</html>", trace=["ingress has a tls section for this host: ssl-redirect sends HTTP to HTTPS"])
    res0 = _ingress_request_inner(state, src, src_ip, req_host, path, method)
    if tls_info is not None:
        res0["tls"] = tls_info
    return res0


def _ingress_request_inner(state: dict, src: dict | None, src_ip: str, req_host: str, path: str, method: str = "GET") -> dict:
    from . import k8s_ctl as C
    ing, entry, rule = ingress_route(state, req_host, path)
    if ing is None:
        return _result(True, status=404, body="default backend - 404", trace=["no Ingress rule matches host/path (default backend)"])
    be = (entry.get("backend") or {}).get("service") or {}
    svc = M.get(state, "Service", M.ns_of(ing), be.get("name", ""))
    if svc is None:
        return _result(True, status=503, body="503 Service Temporarily Unavailable", trace=[f"backend service {be.get('name')} not found"])
    bport = be.get("port") or {}
    sp = None
    for p in svc["spec"].get("ports") or []:
        if (bport.get("number") is not None and int(p.get("port", 0)) == int(bport["number"])) or \
                (bport.get("name") and p.get("name") == bport["name"]):
            sp = p
            break
    if sp is None:
        return _result(True, status=503, body="503 Service Temporarily Unavailable", trace=[f"service {be.get('name')} has no such port"])
    eps = [e for e in C.service_endpoints(state, svc) if e["ready"]]
    if not eps:
        return _result(True, status=503, body="503 Service Temporarily Unavailable", trace=["no ready endpoints for the backend service"])
    ctrl = next((p for p in M.listing(state, "Pod", "ingress-nginx") if M.labels_of(p).get("app.kubernetes.io/name") == "ingress-nginx"), None)
    eps.sort(key=lambda e: M.name_of(e["pod"]) if e.get("pod") else e["ip"])
    rewrite = (ing["metadata"].get("annotations") or {}).get("nginx.ingress.kubernetes.io/rewrite-target")
    up_path = rewrite if rewrite and "$" not in rewrite else path
    for e in eps:
        for ep_port in e["ports"]:
            if ep_port.get("servicePort") == sp.get("port"):
                if e.get("external"):
                    res = _to_external(state, ctrl, e["ip"], ep_port["port"], up_path, f"{M.name_of(svc)}")
                else:
                    res = _to_pod(state, ctrl, ctrl["metadata"].get("_ip", "") if ctrl else "", e["pod"], ep_port["port"], up_path, f"{M.name_of(svc)}", method=method)
                if not res["ok"]:
                    code = 504 if res["errno"] == 28 else 502
                    text = "504 Gateway Time-out" if code == 504 else "502 Bad Gateway"
                    return _result(True, status=code, body=text, trace=res.get("trace") or [])
                return res
    return _result(True, status=503, body="503 Service Temporarily Unavailable")
