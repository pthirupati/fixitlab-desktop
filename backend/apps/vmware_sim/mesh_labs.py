"""Graded service-mesh labs on an Istio-like model (mesh_model.py objects + mesh_traffic.py routing).

A lab = a cluster (namespaces, deployments, services, pods with/without sidecars), manifest files containing the faults and a
checklist graded by PROBES: the grader sends synthetic requests through the model of the APPLIED objects and cluster state
(status, response flag, which version answered, how many requests hit the backends, whether a plaintext client is rejected).
Never on strings in the YAML, except where a collateral constraint is itself a field of the model (a PeerAuthentication mode).
"""

from __future__ import annotations

import hashlib
import textwrap
from typing import Callable

from . import graded_labs
from . import mesh_model as mm
from . import mesh_traffic as mt

LABS = graded_labs.LabSet("mesh", families=("mesh_labs_a", "mesh_labs_b", "mesh_labs_c", "mesh_labs_d",
                                          "practice_service_mesh"))
FIXES: dict[str, Callable[[dict], dict]] = {}
DEFAULT_CLIENT = "shop/sleep"

LIMITATIONS = [
    "This is a MODEL of Istio semantics, not Istio or Envoy: object schemas, validation messages and `istioctl analyze` codes follow "
    "istio.io docs, routing/policy decisions are computed by this lab's own deterministic evaluator.",
    "Modelled: VirtualService/DestinationRule routing at client sidecars and the ingress gateway, subsets, weights, first-match, retries, timeouts, "
    "outlier detection, connection-pool overflow, PeerAuthentication (mesh > namespace > workload > port), AuthorizationPolicy (DENY before ALLOW), "
    "Sidecar egress scoping, outbound traffic policy and ServiceEntry. Not modelled: JWT/RequestAuthentication enforcement, EnvoyFilter, multi-cluster, "
    "locality load balancing, ambient mode, TLS origination, HTTP/2 and gRPC specifics. Linkerd (ServiceProfile, Server and policy.linkerd.io "
    "resources, the linkerd CLI) is NOT modelled: this console is Istio only. JWTs are opaque lab tokens (issuer, audience and expiry are checked, no signature).",
    "Requests are sequences of synthetic probes with a reproducible weighted-choice sequence; latencies are scripted numbers; load balancing is "
    "round-robin. Whether an undefined subset shows as `NR` or `NC` in the access log depends on the Istio version; the lab uses `NR`.",
]


def dedent(s: str) -> str:
    return textwrap.dedent(s).lstrip("\n")


def pod_name(dep: str, gen: int, idx: int) -> str:
    h = hashlib.blake2b(f"{dep}:{gen}".encode(), digest_size=4).hexdigest()
    return f"{dep.split('/')[-1]}-{h[:9]}-{chr(97 + idx) * 3}"


def injected(ns_labels: dict) -> bool:
    return ns_labels.get("istio-injection") == "enabled" or "istio.io/rev" in ns_labels


def build_pods(world: dict, ns_labels: dict, gen: dict, only: str | None = None, old: dict | None = None) -> dict:
    pods = dict(old or {})
    for key, d in world["deploys"].items():
        if only and key != only:
            continue
        ns = key.split("/")[0]
        ov = d.get("sidecar_override") if gen.get(key, 0) == 0 else None   # the override describes the pods created before the lab started
        sidecar = (ov if ov is not None else injected(ns_labels.get(ns, {}))) and d.get("inject", True)
        if ns == "istio-system":
            sidecar = True
        lst = []
        for i in range(d.get("replicas", 1)):
            lst.append({"name": pod_name(key, gen.get(key, 0), i), "ns": ns, "deploy": key.split("/")[1], "labels": dict(d["labels"]),
                        "sa": d.get("sa", "default"), "sidecar": bool(sidecar), "inject": d.get("inject", True), "idx": i})
        pods[key] = lst
    return pods


def deploy(name, ns, app, version="v1", replicas=1, sa=None, behavior=None, calls=None, inject=True, extra_labels=None) -> tuple[str, dict]:
    labels = {"app": app, "version": version, **(extra_labels or {})}
    return f"{ns}/{name}", {"labels": labels, "replicas": replicas, "sa": sa or app, "behavior": behavior or {}, "calls": calls or [], "inject": inject}


def service(name, ns, app, ports=(80,)) -> tuple[str, dict]:
    return f"{ns}/{name}", {"selector": {"app": app}, "ports": [{"name": "http", "port": p} for p in ports]}


def make_world(deploys: list, services: list, ns: dict) -> dict:
    gw = deploy("istio-ingressgateway", "istio-system", "istio-ingressgateway", sa="istio-ingressgateway-service-account",
                extra_labels={"istio": "ingressgateway"})
    gws = service("istio-ingressgateway", "istio-system", "istio-ingressgateway", (80, 443))
    ds = dict(deploys + [gw])
    ds["istio-system/istio-ingressgateway"]["labels"] = {"app": "istio-ingressgateway", "istio": "ingressgateway"}
    return {"deploys": ds, "services": dict(services + [gws]), "namespaces": ns}


def setup(state: dict, world: dict, files: dict, ns_labels: dict, outbound: str = "ALLOW_ANY", readonly: dict | None = None,
          default_ns: str = "shop", raw: tuple = (), tokens: dict | None = None) -> None:
    """`raw` names manifest files that are NOT applied at start (the learner applies them, and they may be rejected by admission);
    `tokens` are the opaque JWT strings of the lab (see mesh_traffic.jwt_authenticate)."""
    labels = {n: dict(ns_labels.get(n, {})) for n in world["namespaces"]}
    gen = {k: 0 for k in world["deploys"]}
    state["world"] = world
    if tokens:
        world["tokens"] = tokens
    state["files"] = dict(files)
    state["cluster"] = {"ns_labels": labels, "gen": gen, "pods": build_pods(world, labels, gen)}
    state["meshconfig"] = {"outbound": outbound}
    state["objs"] = {}
    for name, text in files.items():
        if name.endswith(".yaml") and name != "mesh-config.yaml" and name not in raw:
            objs, errs = mm.parse_manifests(text, default_ns)
            if errs:
                raise ValueError(f"lab file {name} does not validate: {errs}")
            for o in objs:
                state["objs"][mm.okey(o)] = o
    state["readonly"] = readonly or {}
    state["access_logs"] = {}
    state["history"] = []


def pod_of(state: dict, ref: str) -> dict:
    ns, dep = ref.split("/")
    return state["cluster"]["pods"][f"{ns}/{dep}"][0]


def probe(state: dict, src: str, url: str, method: str = "GET", headers: dict | None = None, n: int = 1, concurrent: int = 1,
          via_gateway: bool = False):
    """Run n synthetic requests from the first pod of deploy `src` ('ns/deploy'). -> (responses, Net)."""
    net = mt.Net(state)
    net.state["_concurrent"] = concurrent
    out = []
    import re
    m = re.match(r"^(?:(https?)://)?([^/:]+)(?::(\d+))?(/.*)?$", url)
    scheme, host, port, path = m.group(1) or "http", m.group(2), int(m.group(3) or (443 if m.group(1) == "https" else 80)), m.group(4) or "/"
    hdr = {k.lower(): v for k, v in (headers or {}).items()}
    for i in range(n):
        net.state["_slot"] = i % max(concurrent, 1)
        if via_gateway:
            out.append(ingress(net, hdr.get("host", host), port, path, method, hdr))
        else:
            src_pod = pod_of(state, src)
            out.append(mt.send_http(net, src_pod, host, port, path, method, hdr))
    return out, net


def ingress(net: mt.Net, host: str, port: int, path: str, method: str, headers: dict) -> dict:
    gwpod = net.cl["pods"]["istio-system/istio-ingressgateway"][0]
    gws = [o for o in net.of("Gateway") if (o["spec"].get("selector") or {}) and gwpod["labels"].items() >= o["spec"]["selector"].items()]
    svc = net.world["services"]["istio-system/istio-ingressgateway"]
    if port not in [p["port"] for p in svc["ports"]]:
        return mt.resp(0, "-", "", exit=7, notes=[f"the ingress gateway Service does not expose port {port}"])
    listening = []
    for g in gws:
        for s in g["spec"].get("servers", []):
            sp = s.get("port", {})
            tp = sp.get("targetPort") or sp.get("number")
            if sp.get("number") == port or (tp == port):
                listening.append((g, s))
    if not listening:
        return mt.resp(0, "-", "", exit=7, notes=["no Gateway server listens on this port for the ingress gateway (connection refused)"])
    h = host.split(":")[0]
    hit = [(g, s) for g, s in listening if any(mm.host_matches(x.split("/")[-1], h) for x in s.get("hosts", []))]
    if not hit:
        return mt.resp(404, "NR", "", headers={"server": "istio-envoy"}, notes=[f"no Gateway server on port {port} serves host {h}"])
    g = hit[0][0]
    gkey = f"{g['metadata']['namespace']}/{g['metadata']['name']}"
    src = {"ns": "istio-system", "name": gwpod["name"], "labels": gwpod["labels"], "sa": gwpod["sa"], "sidecar": True}
    r = mt.send_http(net, src, h, 80, path, method, headers, gateway={"key": gkey, "alt": g["metadata"]["name"]})
    return r


# ------------------------------------------------------------------------------------------------ predicates

def codes(rs) -> list[int]:
    return [r["code"] for r in rs]


def p_status(src, url, want=200, method="GET", headers=None, label="", via_gateway=False, n=1):
    def pred(state):
        rs, _ = probe(state, src, url, method, headers, n=n, via_gateway=via_gateway)
        bad = [r for r in rs if r["code"] != want]
        if not bad:
            return True, ""
        r = bad[0]
        what = f"HTTP {r['code']}{' ' + r['flags'] if r['flags'] not in ('-', '') else ''}" if r["code"] else f"curl exit {r['exit']}"
        why = f" ({r['notes'][0]})" if r.get("notes") else ""
        return False, f"{label or src + ' -> ' + url}: expected HTTP {want}, got {what}{why}"
    return pred


def p_all(*preds):
    def pred(state):
        for p in preds:
            ok, why = p(state)
            if not ok:
                return False, why
        return True, ""
    return pred


def sample_share(src, url, version, lo, hi, n=100, headers=None, label=""):
    def pred(state):
        rs, _ = probe(state, src, url, headers=headers, n=n)
        ok_n = sum(1 for r in rs if r["code"] == 200)
        v = sum(1 for r in rs if r["code"] == 200 and r["version"] == version)
        share = 100.0 * v / n
        fails = n - ok_n
        if fails:
            r = next(r for r in rs if r["code"] != 200)
            return False, f"{fails} of {n} requests failed (HTTP {r['code']} {r['flags']}: {(r.get('notes') or [''])[0]})"
        return lo <= share <= hi, f"{label or version} answered {share:.0f}% of {n} requests, expected {lo}-{hi}%"
    return pred


def effective_modes(state: dict, refs: list[str], port: int | None = None) -> dict:
    net = mt.Net(state)
    out = {}
    for ref in refs:
        pod = pod_of(state, ref)
        ports = [port] if port else [p["port"] for k, s in state["world"]["services"].items() if k.split("/")[0] == pod["ns"]
                                       and s["selector"].items() <= pod["labels"].items() for p in s["ports"]]
        out[ref] = {p: mt.effective_pa(net, pod, p) for p in ports}
    return out


def kubectl_get_pods(state: dict, ns: str) -> list[dict]:
    return [p for pl in state["cluster"]["pods"].values() for p in pl if p["ns"] == ns]
