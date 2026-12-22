"""kubectl / istioctl read-only commands of the mesh console (get, describe, proxy-config, proxy-status, x describe).

Everything here is DERIVED from the applied state (cluster, world and Istio objects): nothing is stored and nothing can be
edited through these commands. Output formats follow the real tools closely enough for a learner's muscle memory (column
names, ordering), but they are produced by this model, not by kubectl or istioctl.
"""

from __future__ import annotations

import hashlib
import json
import re

import yaml

from . import mesh_model as mm
from . import mesh_traffic as mt


def flag(a: list[str], *names, default=None):
    for n in names:
        if n in a:
            i = a.index(n)
            if i + 1 < len(a):
                return a[i + 1]
        for x in a:
            if x.startswith(n + "="):
                return x.split("=", 1)[1]
    return default


def ns_of(a: list[str], default="default") -> str:
    return flag(a, "-n", "--namespace", default=default)


def table(rows: list[list], header: list[str]) -> str:
    cols = [header] + [[str(c) for c in r] for r in rows]
    w = [max(len(r[i]) for r in cols) for i in range(len(header))]
    return "\n".join("  ".join(c.ljust(w[i]) for i, c in enumerate(r)).rstrip() for r in cols)


def pod_ip(name: str) -> str:
    h = hashlib.blake2b(name.encode(), digest_size=2).hexdigest()
    return f"10.1.{int(h[:2], 16) % 200}.{int(h[2:], 16) % 250 + 2}"


def cluster_ip(key: str) -> str:
    h = hashlib.blake2b(("svc:" + key).encode(), digest_size=2).hexdigest()
    return f"10.96.{int(h[:2], 16) % 200}.{int(h[2:], 16) % 250 + 2}"


def _labels_str(d: dict) -> str:
    return ",".join(f"{k}={v}" for k, v in d.items())


def _selector(a: list[str]) -> dict:
    sel = flag(a, "-l", "--selector")
    out: dict = {}
    for part in (sel or "").split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip().rstrip("=")] = v.strip()
    return out


def all_pods(st: dict) -> list[dict]:
    return [p for pl in st["cluster"]["pods"].values() for p in pl]


def find_pod(st: dict, ref: str, ns: str):
    """`name`, `name.ns`, `deploy/name`, `deployment/name`, `pod/name` -> the first matching pod."""
    ref = re.sub(r"^(pod|po|deploy|deployment)s?/", "", ref)
    if "." in ref and ns == "default":
        ref, _, ns = ref.partition(".")
    cands = [p for p in all_pods(st) if p["ns"] == ns and (p["name"] == ref or p["name"].startswith(ref + "-") or p["deploy"] == ref)]
    return cands[0] if cands else None


# ------------------------------------------------------------------------------------------------ kubectl get

RES = {"pod": "pods", "pods": "pods", "po": "pods", "svc": "services", "service": "services", "services": "services",
       "deploy": "deployments", "deployment": "deployments", "deployments": "deployments", "ep": "endpoints", "endpoints": "endpoints",
       "sa": "serviceaccounts", "serviceaccount": "serviceaccounts", "serviceaccounts": "serviceaccounts",
       "ns": "namespaces", "namespace": "namespaces", "namespaces": "namespaces"}


def _jsonpath(items: list[dict], expr: str) -> str:
    m = re.fullmatch(r"\{\.items\[(\d+)\]\.metadata\.name\}", expr.strip("'\""))
    if m:
        i = int(m.group(1))
        return items[i]["metadata"]["name"] if i < len(items) else ""
    if expr.strip("'\"") == "{.items[*].metadata.name}":
        return " ".join(x["metadata"]["name"] for x in items)
    m = re.fullmatch(r"\{\.items\[(\d+)\]\.status\.podIP\}", expr.strip("'\""))
    if m and int(m.group(1)) < len(items):
        return items[int(m.group(1))].get("status", {}).get("podIP", "")
    return ""


def kget(st: dict, a: list[str]) -> tuple[bool, str] | None:
    """Core resources. Returns None when `a[0]` is not a core kind (the caller handles Istio kinds)."""
    what = (a[0] if a else "").split(",")[0].lower()
    if what not in RES:
        return None
    kind = RES[what]
    allns = "-A" in a or "--all-namespaces" in a
    ns = ns_of(a)
    out = flag(a, "-o", "--output") or ""
    sel = _selector(a)
    name = a[1] if len(a) > 1 and not a[1].startswith("-") else None
    wide = out == "wide"
    if kind == "namespaces":
        rows = [[n, "Active", "5m"] + ([_labels_str(l)] if "--show-labels" in a else []) for n, l in st["cluster"]["ns_labels"].items()]
        return True, table(rows, ["NAME", "STATUS", "AGE"] + (["LABELS"] if "--show-labels" in a else []))
    if kind == "pods":
        pods = [p for p in all_pods(st) if (allns or p["ns"] == ns) and p["labels"].items() >= sel.items() and (not name or p["name"] == name or p["name"].startswith(name + "-"))]
        if name and not pods:
            return False, f'Error from server (NotFound): pods "{name}" not found'
        items = [{"metadata": {"name": p["name"]}, "status": {"podIP": pod_ip(p["name"])}} for p in pods]
        if out.startswith("jsonpath="):
            return True, _jsonpath(items, out.split("=", 1)[1])
        if out == "name":
            return True, "\n".join(f"pod/{p['name']}" for p in pods)
        if not pods:
            return True, "No resources found" + ("." if allns else f" in {ns} namespace.")
        hdr = (["NAMESPACE"] if allns else []) + ["NAME", "READY", "STATUS", "RESTARTS", "AGE"] + (["IP", "NODE"] if wide else []) + (["LABELS"] if "--show-labels" in a else [])
        rows = [([p["ns"]] if allns else []) + [p["name"], "2/2" if p["sidecar"] else "1/1", "Running", "0", "5m"]
                + ([pod_ip(p["name"]), f"node-{1 + int(pod_ip(p['name']).split('.')[-1]) % 3}"] if wide else [])
                + ([_labels_str(p["labels"])] if "--show-labels" in a else []) for p in pods]
        return True, table(rows, hdr)
    if kind == "services":
        rows = []
        for key, s in st["world"]["services"].items():
            sns, sname = key.split("/")
            if (allns or sns == ns) and (not name or sname == name):
                rows.append(([sns] if allns else []) + [sname, "ClusterIP", cluster_ip(key), "<none>", ",".join(f"{p['port']}/TCP" for p in s["ports"]), "5m"]
                            + ([_labels_str(s["selector"])] if wide else []))
        if not rows:
            return (False, f'Error from server (NotFound): services "{name}" not found') if name else (True, f"No resources found in {ns} namespace.")
        return True, table(rows, (["NAMESPACE"] if allns else []) + ["NAME", "TYPE", "CLUSTER-IP", "EXTERNAL-IP", "PORT(S)", "AGE"] + (["SELECTOR"] if wide else []))
    if kind == "deployments":
        rows = []
        for key, d in st["world"]["deploys"].items():
            dns, dname = key.split("/")
            if (allns or dns == ns) and (not name or dname == name):
                n = d.get("replicas", 1)
                rows.append(([dns] if allns else []) + [dname, f"{n}/{n}", n, n, "5m"])
        if not rows:
            return (False, f'Error from server (NotFound): deployments.apps "{name}" not found') if name else (True, f"No resources found in {ns} namespace.")
        return True, table(rows, (["NAMESPACE"] if allns else []) + ["NAME", "READY", "UP-TO-DATE", "AVAILABLE", "AGE"])
    if kind == "serviceaccounts":
        sas = sorted({(p["ns"], p["sa"]) for p in all_pods(st) if allns or p["ns"] == ns} | {(n, "default") for n in st["cluster"]["ns_labels"] if allns or n == ns})
        rows = [([n] if allns else []) + [s, 0, "5m"] for n, s in sas]
        return True, table(rows, (["NAMESPACE"] if allns else []) + ["NAME", "SECRETS", "AGE"])
    if kind == "endpoints":
        rows = []
        net = mt.Net(st)
        for key, s in st["world"]["services"].items():
            sns, sname = key.split("/")
            if (allns or sns == ns) and (not name or sname == name):
                pods = net.pods_of(key)
                eps = ",".join(f"{pod_ip(p['name'])}:{s['ports'][0].get('target', s['ports'][0]['port'])}" for p in pods) or "<none>"
                rows.append(([sns] if allns else []) + [sname, eps, "5m"])
        return True, table(rows, (["NAMESPACE"] if allns else []) + ["NAME", "ENDPOINTS", "AGE"])
    return None


def kget_multi(st: dict, a: list[str], get_one) -> tuple[bool, str]:
    """`kubectl get vs,dr -n shop`: comma-separated kinds, one table per kind (kubectl prints kind/name rows in one table; this model prints one table per kind)."""
    outs = []
    for k in a[0].split(","):
        ok, out = get_one(st, [k] + a[1:])
        if not ok:
            return False, out
        outs.append(out)
    return True, "\n\n".join(outs)


# ------------------------------------------------------------------------------------------------ kubectl describe

def kdescribe(st: dict, a: list[str]) -> tuple[bool, str]:
    what = (a[0] if a else "").lower()
    ns = ns_of(a)
    name = a[1] if len(a) > 1 and not a[1].startswith("-") else ""
    if not name:
        return False, "error: you must specify the name of the resource to describe"
    if RES.get(what) == "pods":
        p = find_pod(st, name, ns)
        if not p:
            return False, f'Error from server (NotFound): pods "{name}" not found'
        containers = [("app", "docker.io/fixitlab/" + p["deploy"] + ":1.0")] + ([("istio-proxy", "docker.io/istio/proxyv2:1.22.0")] if p["sidecar"] else [])
        lines = [f"Name:             {p['name']}", f"Namespace:        {p['ns']}", f"Service Account:  {p['sa']}", f"Node:             node-1/192.168.0.11",
                 f"Labels:           {_labels_str(p['labels'])}" + (f"\n                  security.istio.io/tlsMode=istio\n                  service.istio.io/canonical-name={p['labels'].get('app', '')}" if p["sidecar"] else ""),
                 "Annotations:      " + ("sidecar.istio.io/status: {\"containers\":[\"istio-proxy\"]}" if p["sidecar"] else "<none>"),
                 "Status:           Running", f"IP:               {pod_ip(p['name'])}", "Containers:"]
        for cn, img in containers:
            lines += [f"  {cn}:", f"    Image:          {img}", "    State:          Running", "    Ready:          True"]
        lines += ["Events:", "  Type    Reason     Age   From               Message", "  ----    ------     ----  ----               -------",
                  f"  Normal  Scheduled  5m    default-scheduler  Successfully assigned {p['ns']}/{p['name']} to node-1"]
        if not p["sidecar"]:
            lines.append("  (no istio-proxy container: the pod was created before injection was enabled for its namespace, or injection is disabled)")
        return True, "\n".join(lines)
    if RES.get(what) == "services":
        key = f"{ns}/{name}"
        s = st["world"]["services"].get(key)
        if not s:
            return False, f'Error from server (NotFound): services "{name}" not found'
        net = mt.Net(st)
        pods = net.pods_of(key)
        return True, "\n".join([f"Name:              {name}", f"Namespace:         {ns}", f"Selector:          {_labels_str(s['selector'])}", "Type:              ClusterIP",
                                f"IP:                {cluster_ip(key)}"] + [f"Port:              http  {p['port']}/TCP" for p in s["ports"]]
                               + [f"Endpoints:         {', '.join(pod_ip(p['name']) + ':' + str(s['ports'][0].get('target', s['ports'][0]['port'])) for p in pods) or '<none>'}"])
    kind = mm.ALIASES.get(what)
    if kind:
        objs = [o for o in st["objs"].values() if o["kind"] == kind and o["metadata"]["namespace"] == ns and o["metadata"]["name"] == name]
        if not objs:
            return False, f'Error from server (NotFound): {kind.lower()}s.{mm.SHORT[kind].split(".", 1)[1]} "{name}" not found'
        o = objs[0]
        body = yaml.safe_dump({"Spec": o["spec"]}, sort_keys=False).replace("Spec:\n", "Spec:\n", 1)
        return True, f"Name:         {name}\nNamespace:    {ns}\nLabels:       <none>\nAPI Version:  {o['apiVersion']}\nKind:         {kind}\n{body}Events:         <none>"
    return False, f'error: the server doesn\'t have a resource type "{what}"'


# ------------------------------------------------------------------------------------------------ istioctl

def _sidecar_pods(st: dict) -> list[dict]:
    return [p for p in all_pods(st) if p["sidecar"]]


def _match_str(m: dict | None) -> str:
    if not m:
        return "/*"
    u = m.get("uri") or {}
    parts = []
    if "exact" in u:
        parts.append(u["exact"])
    elif "prefix" in u:
        parts.append(u["prefix"] + "*")
    elif "regex" in u:
        parts.append(f"regex {u['regex']}")
    else:
        parts.append("/*")
    for k, v in (m.get("headers") or {}).items():
        parts.append(f"header {k}=" + next(iter(v.values())) if isinstance(v, dict) and v else f"header {k}")
    return " & ".join(parts) if parts else "/*"


def istioctl_extra(st: dict, a: list[str]) -> tuple[bool, str] | None:
    sub = a[1] if len(a) > 1 else ""
    if sub == "version":
        return True, "client version: 1.22.0\ncontrol plane version: 1.22.0\ndata plane version: 1.22.0 (" + str(len(_sidecar_pods(st))) + " proxies)"
    if sub in ("proxy-status", "ps"):
        rows = [[f"{p['name']}.{p['ns']}", "Kubernetes", "SYNCED (5m)", "SYNCED (5m)", "SYNCED (5m)", "SYNCED (5m)", "istiod-6b8f7c9d5-x2k4p", "1.22.0"]
                for p in sorted(_sidecar_pods(st), key=lambda p: (p["ns"], p["name"]))]
        return True, table(rows, ["NAME", "CLUSTER", "CDS", "LDS", "EDS", "RDS", "ISTIOD", "VERSION"])
    if sub in ("proxy-config", "pc") and len(a) > 3 and a[2] in ("routes", "route", "r", "clusters", "cluster", "c", "listeners", "listener", "l", "endpoints", "endpoint", "ep"):
        what = a[2][0] if a[2][0] in "rcl" else "e"
        ref = next((x for x in a[3:] if not x.startswith("-")), "")
        name, _, ns = ref.partition(".")
        pod = find_pod(st, name, ns or "default")
        if not pod or not pod["sidecar"]:
            return False, f"Error: unable to retrieve Pod: pod {ref} not found or has no istio-proxy"
        fq_filter = flag(a, "--fqdn")
        port_filter = flag(a, "--port")
        net = mt.Net(st)
        if what == "c":
            rows = []
            for key, s in st["world"]["services"].items():
                sns, sname = key.split("/")
                fq = f"{sname}.{sns}.svc.cluster.local"
                if fq_filter and fq_filter != fq:
                    continue
                dr = mt.find_dr(net, fq, pod["ns"], sns)
                if not mt.sidecar_visible(net, pod, fq, key):
                    continue
                for p in s["ports"]:
                    if port_filter and str(p["port"]) != port_filter:
                        continue
                    rows.append([fq, p["port"], "-", "outbound", "EDS", f"{dr['metadata']['name']}.{dr['metadata']['namespace']}" if dr else ""])
                    for sbs in (dr["spec"].get("subsets") or []) if dr else []:
                        rows.append([fq, p["port"], sbs["name"], "outbound", "EDS", f"{dr['metadata']['name']}.{dr['metadata']['namespace']}"])
            rows += [["BlackHoleCluster", "-", "-", "-", "STATIC", ""], ["PassthroughCluster", "-", "-", "-", "ORIGINAL_DST", ""]]
            return True, table(rows, ["SERVICE FQDN", "PORT", "SUBSET", "DIRECTION", "TYPE", "DESTINATION RULE"])
        if what == "r":
            rows = []
            for key, s in st["world"]["services"].items():
                sns, sname = key.split("/")
                fq = f"{sname}.{sns}.svc.cluster.local"
                if fq_filter and fq_filter != fq:
                    continue
                if not mt.sidecar_visible(net, pod, fq, key):
                    continue
                vs = [o for o in net.of("VirtualService") if any(mm.host_matches(mm.fqdn(h, o["metadata"]["namespace"]), fq) for h in o["spec"].get("hosts", []))
                      and "mesh" in (o["spec"].get("gateways") or ["mesh"])]
                for p in s["ports"]:
                    if port_filter and str(p["port"]) != port_filter:
                        continue
                    if not vs:
                        rows.append([str(p["port"]), f"{sname}.{sns}.svc.cluster.local:{p['port']}", "*", "/*", ""])
                        continue
                    for o in vs[:1]:
                        for h in o["spec"].get("http") or []:
                            for m in (h.get("match") or [None]):
                                rows.append([str(p["port"]), f"{sname}.{sns}.svc.cluster.local:{p['port']}", "*", _match_str(m), f"{o['metadata']['name']}.{o['metadata']['namespace']}"])
            return True, table(rows, ["NAME", "VHOST NAME", "DOMAINS", "MATCH", "VIRTUAL SERVICE"])
        if what == "l":
            ports = sorted({p["port"] for key, s in st["world"]["services"].items() for p in s["ports"] if not key.startswith("istio-system")})
            rows = [["0.0.0.0", 15001, "ALL", "PassthroughCluster" if net.mode == "ALLOW_ANY" else "BlackHoleCluster"], ["0.0.0.0", 15006, "Addr: *:15006", "Non-HTTP/Non-TCP"]]
            rows += [["0.0.0.0", pt, "Trans: raw_buffer; App: http/1.1,h2c", f"Route: {pt}"] for pt in ports if not port_filter or str(pt) == port_filter]
            return True, table(rows, ["ADDRESS", "PORT", "MATCH", "DESTINATION"])
        return None
    if sub == "x" and len(a) > 3 and a[2] == "describe" and a[3] in ("pod", "po"):
        ref = a[4] if len(a) > 4 else ""
        ns = ns_of(a)
        name, _, ns2 = ref.partition(".")
        pod = find_pod(st, name, ns2 or ns)
        if not pod:
            return False, f'Error: pods "{ref}" not found'
        if not pod["sidecar"]:
            return False, f"Error: pod {pod['name']}.{pod['ns']} has no Istio proxy: nothing to describe (is the namespace injected and the pod restarted?)"
        net = mt.Net(st)
        out = [f"Pod: {pod['name']}.{pod['ns']}", "   Pod Revision: default", "   Pod Ports: " + ", ".join([f"{p['port']} ({pod['deploy']})" for key, s in st["world"]["services"].items()
                                                                                                   if key.split("/")[0] == pod["ns"] and s["selector"].items() <= pod["labels"].items() for p in s["ports"]][:3] + ["15090 (istio-proxy)"]),
               "--------------------"]
        svcs = [(k, s) for k, s in st["world"]["services"].items() if k.split("/")[0] == pod["ns"] and s["selector"].items() <= pod["labels"].items()]
        for key, s in svcs:
            sns, sname = key.split("/")
            fq = f"{sname}.{sns}.svc.cluster.local"
            out.append(f"Service: {sname}")
            for p in s["ports"]:
                out.append(f"   Port: http {p['port']}/HTTP targets pod port {p.get('target', p['port'])}")
            dr = mt.find_dr(net, fq, sns, sns)
            if dr:
                subs = dr["spec"].get("subsets") or []
                match = [x["name"] for x in subs if pod["labels"].items() >= (x.get("labels") or {}).items()]
                out.append(f"DestinationRule: {dr['metadata']['name']} for \"{dr['spec']['host']}\"")
                if match:
                    out.append(f"   Matching subsets: {','.join(match)}")
                other = [x["name"] for x in subs if x["name"] not in match]
                if other:
                    out.append(f"   (Non-matching subsets {','.join(other)})")
                out.append("   No Traffic Policy" if not dr["spec"].get("trafficPolicy") else "   Traffic Policy: " + ", ".join(dr["spec"]["trafficPolicy"].keys()))
            for o in net.of("VirtualService"):
                if any(mm.host_matches(mm.fqdn(h, o["metadata"]["namespace"]), fq) for h in o["spec"].get("hosts", [])):
                    out.append(f"VirtualService: {o['metadata']['name']}")
                    out.append(f"   {len(o['spec'].get('http') or [])} HTTP route(s)")
        modes = {mt.effective_pa(net, pod, p["port"]) for key, s in svcs for p in s["ports"]} or {"PERMISSIVE"}
        out.append("Effective PeerAuthentication:")
        out.append("   Workload mTLS mode: " + ("/".join(sorted(modes)) if len(modes) > 1 else next(iter(modes))))
        out.append("Skipping Gateway information (no ingress gateway pods)" if not any(p["labels"].get("istio") == "ingressgateway" for p in all_pods(st)) else "")
        return True, "\n".join(x for x in out if x != "")
    if sub == "x" and len(a) > 3 and a[2] == "authz" and a[3] == "check":
        ref = a[4] if len(a) > 4 else ""
        pod = find_pod(st, ref.partition(".")[0], ref.partition(".")[2] or ns_of(a))
        if not pod or not pod["sidecar"]:
            return False, f"Error: pod {ref} not found or has no istio-proxy"
        net = mt.Net(st)
        rows = []
        for o in net.of("AuthorizationPolicy"):
            ns = o["metadata"]["namespace"]
            sel = (o["spec"].get("selector") or {}).get("matchLabels")
            if ns in (pod["ns"], mt.ROOT_NS) and (not sel or (ns == pod["ns"] and pod["labels"].items() >= sel.items())):
                rows.append([o["spec"].get("action", "ALLOW"), f"{o['metadata']['name']}.{ns}", len(o["spec"].get("rules") or [])])
        return True, table(rows, ["ACTION", "AuthorizationPolicy", "RULES"]) if rows else "No authorization policy applies to this workload (everything is allowed)."
    return None
