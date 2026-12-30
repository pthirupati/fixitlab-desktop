"""Service-mesh practice labs composed from independent faults, one namespace and one manifest per fault."""

from __future__ import annotations

import yaml

from . import mesh_model as mm
from . import mesh_traffic as mt
from .mesh_labs import LABS, LIMITATIONS, deploy, effective_modes, make_world, probe, service, setup
from .practice_ctr_combo import Fault, constraints_of, tasks_of, ticket_of, title_of
from .practice_service_mesh_plan import PLAN

NET, SEC = "networking.istio.io/v1", "security.istio.io/v1"


def _dump(*docs):
    return "---\n".join(yaml.safe_dump(d, sort_keys=False) for d in docs)


def _obj(api, kind, name, ns, spec):
    return {"apiVersion": api, "kind": kind, "metadata": {"name": name, "namespace": ns}, "spec": spec}


def _vs(name, ns, http, hosts=None, gateways=None):
    spec = {"hosts": hosts or [name]}
    if gateways:
        spec["gateways"] = gateways
    spec["http"] = http
    return _obj(NET, "VirtualService", name, ns, spec)


def _dr(name, ns, subsets=("v1", "v2"), labels=None, policy=None):
    spec = {"host": name}
    if subsets:
        spec["subsets"] = [{"name": s, "labels": {"version": (labels or {}).get(s, s)}} for s in subsets]
    if policy:
        spec["trafficPolicy"] = policy
    return _obj(NET, "DestinationRule", name, ns, spec)


def _to(host, subset=None, weight=None):
    r = {"destination": {"host": host, **({"subset": subset} if subset else {})}}
    if weight is not None:
        r["weight"] = weight
    return r


def _policy(name, ns, app, spec):
    return _obj(SEC, "AuthorizationPolicy", name, ns, {"selector": {"matchLabels": {"app": app}}, **spec})


def _workload(b, ns, name, versions=("v1",), replicas=1, behavior=None, inject=True, port=80):
    b["ns"][ns] = {"istio-injection": "enabled"} if inject else {}
    for v in versions:
        b["deploys"].append(deploy(f"{name}-{v}" if len(versions) > 1 else name, ns, name, v, replicas, sa=name,
                                   behavior=(behavior or {}).get(v) if behavior else None))
    b["services"].append(service(name, ns, name, (port,)))


def _client(b, ns, inject=True):
    b["ns"].setdefault(ns, {"istio-injection": "enabled"} if inject else {})
    b["deploys"].append(deploy("sleep", ns, "sleep"))


def _rs(state, ns, url, n=1, headers=None, method="GET", client="sleep", gateway=False):
    return probe(state, f"{ns}/{client}", url, method, headers, n=n, via_gateway=gateway)


def _all_ok(state, ns, url, n=20, headers=None, version=None, label="", gateway=False):
    rs, _ = _rs(state, ns, url, n=n, headers=headers, gateway=gateway)
    bad = next((r for r in rs if r["code"] != 200), None)
    if bad:
        return False, f"{label or url}: a request returned {bad['code'] or 'a connection error'} {bad['flags']} ({(bad.get('notes') or [''])[0]})"
    if version and any(r["version"] != version for r in rs):
        return False, f"{label or url}: every request should be answered by version {version}"
    return True, ""


def _share(state, ns, url, version, lo, hi):
    rs, _ = _rs(state, ns, url, n=100)
    if any(r["code"] != 200 for r in rs):
        return False, f"some requests to {url} fail"
    got = sum(1 for r in rs if r["version"] == version)
    return lo <= got <= hi, f"{version} answered {got}% of the requests to {url}; expected {lo}-{hi}%"


FAULTS: list[Fault] = []


def fault(key, title, topics, build, docs, fixed, check, *, more=(), keep=(), **kw):
    """`docs` is the applied (broken) manifest of namespace `key`, `fixed` the reference one."""
    def _setup(b):
        build(b)
        if docs is not None:
            b["files"][f"{key}.yaml"] = _dump(*docs)

    fix = list(more)
    if fixed is not None:
        fix = [("edit", f"{key}.yaml", _dump(*fixed)), f"kubectl apply -f {key}.yaml"] + fix
    FAULTS.append(Fault(key=key, title=title, topics=tuple(topics.split()), setup=_setup, check=check, fix=tuple(fix), keep=tuple(keep), **kw))


def _one(ns, name, versions=("v1",), **kw):
    def build(b):
        _workload(b, ns, name, versions, **kw)
        _client(b, ns)
    return build


U = "http://{0}.{1}/{0}".format


# 1 ── plaintext client against STRICT
def _b_strict(b):
    _workload(b, "vault", "keys")
    b["ns"]["vaultjobs"] = {}
    b["deploys"].append(deploy("rotator", "vaultjobs", "rotator"))
    _client(b, "vault")


_PA_STRICT = _obj(SEC, "PeerAuthentication", "default", "vault", {"mtls": {"mode": "STRICT"}})


def _keys_strict(s):
    mode = effective_modes(s, ["vault/keys"])["vault/keys"]
    return all(v == "STRICT" for v in mode.values()), "keys in namespace vault must stay on STRICT mTLS"


def _c_strict(s):
    rs, _ = probe(s, "vaultjobs/rotator", "http://keys.vault/keys")
    if rs[0]["code"] != 200:
        return False, "the rotator job still cannot call keys.vault"
    return _keys_strict(s)


fault("vault", "a job outside the mesh cannot call keys", "operate-mtls learn-sidecar", _b_strict, [_PA_STRICT], None, _c_strict,
      task="The rotator job (namespace vaultjobs) reaches http://keys.vault/keys while keys stays STRICT",
      hint="Enrol the job's namespace in the mesh (istio-injection=enabled) and restart the deployment so it gets a sidecar.",
      symptom="The `rotator` job in namespace `vaultjobs` gets 'connection reset' calling keys.vault, which enforces STRICT mTLS. mTLS must not be relaxed.",
      look="kubectl get pods -n vaultjobs (READY column); kubectl get peerauthentication -n vault",
      cause="The job runs without a sidecar, so it speaks plaintext to a STRICT server.",
      more=("kubectl label namespace vaultjobs istio-injection=enabled", "kubectl rollout restart deployment/rotator -n vaultjobs"),
      objective="Bring a client into the mesh instead of weakening mTLS", learn="Sidecars are injected at pod creation", keep=(_keys_strict,))


# 2 ── PERMISSIVE where STRICT is required
def _pa(mode):
    return _obj(SEC, "PeerAuthentication", "default", "ledger", {"mtls": {"mode": mode}})


def _c_perm(s):
    mode = effective_modes(s, ["ledger/books"])["ledger/books"]
    if not all(v == "STRICT" for v in mode.values()):
        return False, "books still accepts plaintext: the namespace must be STRICT"
    return _all_ok(s, "ledger", U("books", "ledger"))


fault("ledger", "books still accepts plaintext", "operate-mtls automation-observability", _one("ledger", "books"), [_pa("PERMISSIVE")], [_pa("STRICT")], _c_perm,
      task="Namespace ledger enforces STRICT mTLS and its mesh client still works",
      hint="Set mtls.mode to STRICT in ledger.yaml and apply it.",
      symptom="Audit: traffic to `books` in namespace `ledger` may arrive unencrypted. Policy requires mutual TLS only.",
      look="kubectl get peerauthentication -n ledger -o yaml", cause="The PeerAuthentication is PERMISSIVE.",
      objective="Enforce mutual TLS for a namespace", learn="PERMISSIVE versus STRICT")


# 3 ── injection missing
def _b_inject(b):
    _workload(b, "shipping", "parcels", replicas=2, inject=False)
    _client(b, "shipping", inject=False)


def _c_inject(s):
    pods = [p for pl in s["cluster"]["pods"].values() for p in pl if p["ns"] == "shipping"]
    if not all(p["sidecar"] for p in pods):
        return False, "some pods in shipping still run without a sidecar"
    return _all_ok(s, "shipping", U("parcels", "shipping"))


fault("shipping", "shipping pods have no sidecar", "learn-sidecar automation-observability", _b_inject, None, None, _c_inject,
      task="Every pod in namespace shipping runs with an Istio sidecar",
      hint="Label the namespace istio-injection=enabled, then restart the deployments.",
      symptom="No mesh metrics exist for namespace `shipping`: its pods show READY 1/1.",
      look="kubectl get ns --show-labels; kubectl get pods -n shipping", cause="The namespace is not labelled for injection.",
      more=("kubectl label namespace shipping istio-injection=enabled", "kubectl rollout restart deployment/parcels -n shipping",
            "kubectl rollout restart deployment/sleep -n shipping"),
      objective="Add workloads to the mesh", learn="The istio-injection label")


# 4 ── subset labels do not match
def _vs_sub(sub):
    return _vs("profile", "members", [{"route": [_to("profile", sub)]}])


fault("members", "profile returns 503 for its new subset", "build-traffic-split backup-canary", _one("members", "profile", ("v1", "v2")),
      [_vs_sub("v2"), _dr("profile", "members", labels={"v2": "v-2"})], [_vs_sub("v2"), _dr("profile", "members")],
      lambda s: _all_ok(s, "members", U("profile", "members"), version="v2", label="profile"),
      task="All traffic to profile is answered by version v2 without errors",
      hint="Compare the subset labels in the DestinationRule with the pod labels.",
      symptom="After routing `profile` (namespace `members`) to v2, every request fails with 503 UH.",
      look="kubectl get pods -n members --show-labels; kubectl get destinationrule -n members -o yaml",
      cause="Subset v2 selects version=v-2, which no pod carries.",
      objective="Make subset labels match pods", learn="DestinationRule subsets")


# 5 ── wrong canary weights
def _vs_w(a, c):
    return _vs("pricing", "market", [{"route": [_to("pricing", "v1", a), _to("pricing", "v2", c)]}])


fault("market", "the pricing canary takes too much traffic", "build-traffic-split backup-canary", _one("market", "pricing", ("v1", "v2")),
      [_vs_w(50, 50), _dr("pricing", "market")], [_vs_w(90, 10), _dr("pricing", "market")],
      lambda s: _share(s, "market", U("pricing", "market"), "v2", 5, 15),
      task="pricing sends about 90% of requests to v1 and 10% to v2",
      hint="Set the route weights to 90 and 10.",
      symptom="The `pricing` canary (namespace `market`) was meant to receive 10% of traffic; it is receiving half.",
      look="kubectl get virtualservice -n market -o yaml", cause="The weights are 50/50.",
      objective="Control a canary with route weights", learn="Weighted routing")


# 6 ── header route shadowed by a default route
_BETA = {"match": [{"headers": {"x-beta": {"exact": "true"}}}], "route": [_to("search", "v2")]}
_DEF = {"route": [_to("search", "v1")]}


def _c_order(s):
    ok = _all_ok(s, "finder", U("search", "finder"), headers={"x-beta": "true"}, version="v2", label="beta users")
    if not ok[0]:
        return ok
    return _all_ok(s, "finder", U("search", "finder"), version="v1", label="everyone else")


fault("finder", "beta users never reach search v2", "build-traffic-split backup-canary observability-gateway", _one("finder", "search", ("v1", "v2")),
      [_vs("search", "finder", [_DEF, _BETA]), _dr("search", "finder")], [_vs("search", "finder", [_BETA, _DEF]), _dr("search", "finder")], _c_order,
      task="Requests with header x-beta: true reach search v2; all others reach v1",
      hint="Rules are evaluated top to bottom: put the header match first.",
      symptom="In namespace `finder`, requests carrying `x-beta: true` should reach search v2 but get v1.",
      look="kubectl get virtualservice search -n finder -o yaml", cause="The catch-all route comes before the header match.",
      objective="Order VirtualService rules correctly", learn="First matching rule wins")


# 7 ── header name typo
def _vs_hdr(h):
    return _vs("feed", "social", [{"match": [{"headers": {h: {"exact": "qa"}}}], "route": [_to("feed", "v2")]}, {"route": [_to("feed", "v1")]}])


def _c_hdr(s):
    ok = _all_ok(s, "social", U("feed", "social"), headers={"x-team": "qa"}, version="v2", label="the QA team")
    if not ok[0]:
        return ok
    return _all_ok(s, "social", U("feed", "social"), version="v1", label="everyone else")


fault("social", "the QA header route never matches", "build-traffic-split observability-gateway", _one("social", "feed", ("v1", "v2")),
      [_vs_hdr("x_team"), _dr("feed", "social")], [_vs_hdr("x-team"), _dr("feed", "social")], _c_hdr,
      task="Requests with header x-team: qa reach feed v2; all others reach v1",
      hint="Check the exact header name in the match.",
      symptom="The QA team sends `x-team: qa` to `feed` (namespace `social`) and should see v2, but never does.",
      look="kubectl get virtualservice feed -n social -o yaml", cause="The rule matches header x_team, not x-team.",
      objective="Debug a header match", learn="Header-based routing")


# 8 ── authorization allows the wrong identity
def _allow(sa):
    return _policy("orders-callers", "trade", "orders", {"action": "ALLOW", "rules": [{"from": [{"source": {"principals": [f"cluster.local/ns/trade/sa/{sa}"]}}]}]})


def _b_authz(b):
    _workload(b, "trade", "orders")
    _client(b, "trade")
    b["deploys"].append(deploy("visitor", "trade", "visitor"))


def _c_authz(s):
    ok = _all_ok(s, "trade", U("orders", "trade"), n=3, label="sleep -> orders")
    if not ok[0]:
        return ok
    rs, _ = _rs(s, "trade", U("orders", "trade"), client="visitor")
    return rs[0]["code"] == 403, "other workloads (visitor) must still be refused with 403"


fault("trade", "the orders policy rejects its real caller", "troubleshoot-authorization", _b_authz, [_allow("sleeper")], [_allow("sleep")], _c_authz,
      task="Only service account sleep in trade may call orders, and it succeeds",
      hint="The principal is cluster.local/ns/<namespace>/sa/<service account>.",
      symptom="`sleep` in namespace `trade` gets 403 from orders. Only it should be allowed.",
      look="kubectl get authorizationpolicy -n trade -o yaml", cause="The allowed principal names a service account that does not exist.",
      objective="Fix an identity in an authorization policy", learn="Principals in AuthorizationPolicy")


# 9 ── DENY rule too broad
def _deny(methods):
    return _policy("docs-guard", "library", "documents", {"action": "DENY", "rules": [{"to": [{"operation": {"methods": methods}}]}]})


def _c_deny(s):
    ok = _all_ok(s, "library", U("documents", "library"), n=3, label="reading documents")
    if not ok[0]:
        return ok
    rs, _ = _rs(s, "library", U("documents", "library"), method="DELETE")
    return rs[0]["code"] == 403, "DELETE must still be denied"


fault("library", "a deny rule blocks reads", "troubleshoot-authorization", _one("library", "documents"), [_deny(["GET", "DELETE"])], [_deny(["DELETE"])], _c_deny,
      task="documents can be read (GET) but DELETE is refused",
      hint="The DENY rule should list only DELETE.",
      symptom="Reading from `documents` (namespace `library`) returns 403. Only deletion was meant to be forbidden.",
      look="kubectl get authorizationpolicy -n library -o yaml", cause="The DENY rule also lists GET.",
      objective="Narrow a DENY policy", learn="DENY is evaluated before ALLOW")


# 10 ── write protection missing
_NODEL = _policy("audit-readonly", "records", "audit", {"action": "ALLOW", "rules": [{"to": [{"operation": {"methods": ["GET"]}}]}]})


def _c_ro(s):
    ok = _all_ok(s, "records", U("audit", "records"), n=3, label="reading audit records")
    if not ok[0]:
        return ok
    for m in ("POST", "DELETE"):
        rs, _ = _rs(s, "records", U("audit", "records"), method=m)
        if rs[0]["code"] != 403:
            return False, f"{m} to audit still succeeds: only GET may be allowed"
    return True, ""


fault("records", "anyone can modify audit records", "troubleshoot-authorization", _one("records", "audit"), [], [_NODEL], _c_ro,
      task="audit accepts GET only; POST and DELETE get 403",
      hint="Add an ALLOW AuthorizationPolicy selecting app=audit whose only operation is GET (write it in records.yaml).",
      symptom="The `audit` service (namespace `records`) must be read-only for callers, yet POST and DELETE succeed.",
      look="kubectl get authorizationpolicy -n records", cause="No authorization policy exists.",
      objective="Write a least-privilege policy", learn="An ALLOW policy denies everything it does not list")


# 11 ── route timeout too short
def _vs_to(t):
    return _vs("statements", "banking", [{"route": [_to("statements")], "timeout": t}])


fault("banking", "statements times out", "production-retries integration-failover",
      _one("banking", "statements", behavior={"v1": {"latency_ms": 2000}}), [_vs_to("0.5s")], [_vs_to("5s")],
      lambda s: _all_ok(s, "banking", U("statements", "banking"), n=5, label="statements"),
      task="Requests to statements succeed (it needs about 2 seconds)",
      hint="Raise the route timeout above the backend's latency, for example 5s.",
      symptom="`statements` (namespace `banking`) returns 504 UT. It normally takes about 2 seconds to answer.",
      look="kubectl get virtualservice -n banking -o yaml", cause="The route timeout is 0.5s.",
      objective="Set a timeout that fits the backend", learn="Route timeouts")


# 12 ── retries disabled against a flaky backend
def _vs_retry(spec):
    return _vs("quotes", "broker", [{"route": [_to("quotes")], "retries": spec}])


def _c_retry(s):
    ok = _all_ok(s, "broker", U("quotes", "broker"), n=40, label="quotes")
    if not ok[0]:
        return ok
    vs = [o for o in s["objs"].values() if o["kind"] == "VirtualService" and o["metadata"]["namespace"] == "broker"]
    att = int(((vs[0]["spec"]["http"][0].get("retries") or {}).get("attempts", 0))) if vs else 0
    return 0 < att <= 5, "keep a bounded retry policy (1 to 5 attempts)"


fault("broker", "quotes fails every other call", "production-retries integration-failover",
      _one("broker", "quotes", behavior={"v1": {"fail_every": 2}}),
      [_vs_retry({"attempts": 0})], [_vs_retry({"attempts": 3, "retryOn": "5xx", "perTryTimeout": "2s"})], _c_retry,
      task="Clients of quotes see no errors thanks to a bounded retry policy",
      hint="Add retries with attempts 3 and retryOn 5xx.",
      symptom="The `quotes` backend (namespace `broker`) returns sporadic 503s and callers see them. The mesh should retry.",
      look="kubectl get virtualservice quotes -n broker -o yaml", cause="Retries are set to 0 attempts.",
      objective="Configure retries for transient errors", learn="retries and retryOn")


# 13 ── left-over fault injection (abort)
_PLAIN = [{"route": [_to("cart")]}]
_ABORT = [{"fault": {"abort": {"httpStatus": 500, "percentage": {"value": 40}}}, "route": [_to("cart")]}]
fault("checkout", "a chaos experiment is still failing cart calls", "production-retries observability-gateway automation-observability",
      _one("checkout", "cart"), [_vs("cart", "checkout", _ABORT)], [_vs("cart", "checkout", _PLAIN)],
      lambda s: _all_ok(s, "checkout", U("cart", "checkout"), n=50, label="cart"),
      task="All requests to cart succeed",
      hint="Remove the fault section from the VirtualService.",
      symptom="About 40% of calls to `cart` (namespace `checkout`) fail with 500, although its pods log no errors.",
      look="kubectl get virtualservice cart -n checkout -o yaml", cause="A fault.abort block injects HTTP 500.",
      objective="Recognise injected faults", learn="The FI response flag")


# 14 ── left-over delay injection
def _inv(f):
    return _vs("stock", "depot", [{**({"fault": f} if f else {}), "route": [_to("stock")]}])


def _c_delay(s):
    rs, _ = _rs(s, "depot", U("stock", "depot"), n=20)
    if any(r["code"] != 200 for r in rs):
        return False, "requests to stock fail"
    return max(r["latency"] for r in rs) < 1000, "some requests to stock still take seconds"


fault("depot", "stock is slow because of an injected delay", "production-retries automation-observability", _one("depot", "stock"),
      [_inv({"delay": {"fixedDelay": "7s", "percentage": {"value": 100}}})], [_inv(None)], _c_delay,
      task="Requests to stock answer in under one second",
      hint="Remove the delay fault from the VirtualService.",
      symptom="Every call to `stock` (namespace `depot`) takes about 7 seconds, but the service itself is fast.",
      look="kubectl get virtualservice stock -n depot -o yaml", cause="A fault.delay of 7s was left in place.",
      objective="Find the source of added latency", learn="Delay injection")


# 15 ── gateway host
def _gw(ns, name, host):
    return _obj(NET, "Gateway", name, ns, {"selector": {"istio": "ingressgateway"}, "servers": [
        {"port": {"number": 80, "name": "http", "protocol": "HTTP"}, "hosts": [host]}]})


def _ext(state, ns, host, path, label):
    return _all_ok(state, ns, f"http://{host}{path}", n=3, gateway=True, label=label)


def _front(host, gw):
    return _vs("storefront", "retail", [{"route": [_to("storefront")]}], hosts=[host], gateways=[gw])


fault("retail", "the shop site returns 404 at the gateway", "observability-gateway", _one("retail", "storefront"),
      [_gw("retail", "shop-gw", "shop.example.org"), _front("shop.example.com", "shop-gw")],
      [_gw("retail", "shop-gw", "shop.example.com"), _front("shop.example.com", "shop-gw")],
      lambda s: _ext(s, "retail", "shop.example.com", "/", "http://shop.example.com/"),
      task="http://shop.example.com/ answers through the ingress gateway",
      hint="The Gateway server must list the host the VirtualService uses.",
      symptom="http://shop.example.com/ returns 404 (namespace `retail`).",
      look="kubectl get gateway,virtualservice -n retail -o yaml", cause="The Gateway serves shop.example.org, not shop.example.com.",
      objective="Expose a host through a Gateway", learn="Gateway server hosts")


# 16 ── VirtualService bound to the wrong gateway
def _portal(gw):
    return _vs("portal", "staff", [{"route": [_to("portal")]}], hosts=["staff.example.com"], gateways=[gw])


fault("staff", "the staff portal route is not bound to its gateway", "observability-gateway", _one("staff", "portal"),
      [_gw("staff", "staff-gw", "staff.example.com"), _portal("staff-gateway")], [_gw("staff", "staff-gw", "staff.example.com"), _portal("staff-gw")],
      lambda s: _ext(s, "staff", "staff.example.com", "/", "http://staff.example.com/"),
      task="http://staff.example.com/ answers through the ingress gateway",
      hint="The gateways field of the VirtualService must name the Gateway.",
      symptom="http://staff.example.com/ returns 404 although Gateway `staff-gw` (namespace `staff`) serves that host.",
      look="istioctl analyze -n staff", cause="The VirtualService references a gateway name that does not exist.",
      objective="Bind a route to a gateway", learn="The gateways field")


# 17 ── DestinationRule disables TLS against STRICT
_PA_PAY = _obj(SEC, "PeerAuthentication", "default", "wallet", {"mtls": {"mode": "STRICT"}})


def _dr_tls(mode):
    return _dr("balance", "wallet", subsets=None, policy={"tls": {"mode": mode}})


def _c_tls(s):
    mode = effective_modes(s, ["wallet/balance"])["wallet/balance"]
    if not all(v == "STRICT" for v in mode.values()):
        return False, "balance must stay on STRICT mTLS"
    return _all_ok(s, "wallet", U("balance", "wallet"), n=5, label="balance")


fault("wallet", "a DestinationRule switches TLS off for balance", "operate-mtls integration-failover", _one("wallet", "balance"),
      [_PA_PAY, _dr_tls("DISABLE")], [_PA_PAY, _dr_tls("ISTIO_MUTUAL")], _c_tls,
      task="Calls to balance succeed with STRICT mTLS still enforced",
      hint="Set the DestinationRule tls mode to ISTIO_MUTUAL (do not relax the PeerAuthentication).",
      symptom="Every call to `balance` (namespace `wallet`) returns 503 since a DestinationRule was added.",
      look="kubectl get destinationrule,peerauthentication -n wallet -o yaml", cause="The client is told to send plaintext to a STRICT server.",
      objective="Align client and server TLS settings", learn="DestinationRule tls modes")


# 18 ── mirroring back to the live version
def _vs_mirror(sub):
    return _vs("ranking", "discovery", [{"route": [_to("ranking", "v1")], "mirror": {"host": "ranking", "subset": sub}, "mirrorPercentage": {"value": 100}}])


def _c_mirror(s):
    rs, net = _rs(s, "discovery", U("ranking", "discovery"), n=20)
    if any(r["code"] != 200 or r["version"] != "v1" for r in rs):
        return False, "users must be answered by ranking v1"
    return net.mirrored.get("ranking-v2", 0) > 0 and net.mirrored.get("ranking-v1", 0) == 0, "the shadow copies must go to v2, not back to v1"


fault("discovery", "shadow traffic doubles the load on live ranking", "backup-canary automation-observability", _one("discovery", "ranking", ("v1", "v2")),
      [_vs_mirror("v1"), _dr("ranking", "discovery")], [_vs_mirror("v2"), _dr("ranking", "discovery")], _c_mirror,
      task="ranking v1 serves users and a copy of the traffic is mirrored to v2",
      hint="Point mirror.subset at v2.",
      symptom="`ranking` v1 (namespace `discovery`) receives double traffic since shadow testing of v2 started; v2 receives nothing.",
      look="kubectl get virtualservice ranking -n discovery -o yaml", cause="The mirror destination is the live subset v1.",
      objective="Mirror traffic to the right version", learn="Traffic mirroring")


# 19 ── no outlier detection
_EJECT = _dr("geo", "atlas", subsets=None, policy={"outlierDetection": {"consecutive5xxErrors": 1, "interval": "5s", "baseEjectionTime": "30s", "maxEjectionPercent": 50}})
_NORETRY = _vs("geo", "atlas", [{"route": [_to("geo")], "retries": {"attempts": 0}}])


def _c_outlier(s):
    rs, _ = _rs(s, "atlas", U("geo", "atlas"), n=60)
    bad = sum(1 for r in rs if r["code"] != 200)
    return bad <= 3, f"{bad} of 60 requests to geo still fail: the unhealthy pod is not being ejected"


fault("atlas", "one bad geo pod keeps receiving requests", "security-circuit-breaker integration-failover",
      _one("atlas", "geo", replicas=3, behavior={"v1": {"bad_idx": [0]}}), [_NORETRY], [_NORETRY, _EJECT], _c_outlier,
      task="The failing geo pod is ejected by outlier detection",
      hint="Add a DestinationRule with outlierDetection (consecutive5xxErrors: 1, maxEjectionPercent: 50).",
      symptom="One of the three `geo` pods (namespace `atlas`) always returns 503, so a third of requests fail.",
      look="kubectl logs on the geo pods; kubectl get destinationrule -n atlas", cause="Nothing removes the unhealthy endpoint from load balancing.",
      objective="Eject unhealthy endpoints", learn="outlierDetection")


# 20 ── circuit breaker far too tight
def _pool(n):
    return _dr("uploads", "files", subsets=None, policy={"connectionPool": {"tcp": {"maxConnections": n}, "http": {"http1MaxPendingRequests": n}}})


def _c_pool(s):
    rs, _ = probe(s, "files/sleep", "http://uploads.files/uploads", n=20, concurrent=20)
    bad = sum(1 for r in rs if r["code"] != 200)
    if bad:
        return False, f"{bad} of 20 concurrent requests are rejected by the connection pool"
    drs = [o for o in s["objs"].values() if o["kind"] == "DestinationRule" and o["metadata"]["namespace"] == "files"]
    pool = (drs[0]["spec"].get("trafficPolicy") or {}).get("connectionPool") if drs else None
    cap = ((pool or {}).get("tcp") or {}).get("maxConnections")
    return bool(pool) and cap is not None and cap <= 200, "keep a circuit breaker: maxConnections of at most 200"


fault("files", "the uploads circuit breaker rejects normal load", "security-circuit-breaker", _one("files", "uploads"), [_pool(1)], [_pool(50)], _c_pool,
      task="20 concurrent requests to uploads succeed with a circuit breaker still in place",
      hint="Raise maxConnections and http1MaxPendingRequests (for example to 50).",
      symptom="Under 20 parallel requests `uploads` (namespace `files`) answers 503 UO.",
      look="kubectl get destinationrule uploads -n files -o yaml", cause="The connection pool allows one connection and one pending request.",
      objective="Size a circuit breaker", learn="connectionPool and the UO flag")


# 21 ── misspelt destination host
def _vs_dest(h):
    return _vs("invoices", "accounts", [{"route": [_to(h)]}])


fault("accounts", "invoices routes to a service that does not exist", "build-traffic-split production-retries", _one("accounts", "invoices"),
      [_vs_dest("invoice")], [_vs_dest("invoices")], lambda s: _all_ok(s, "accounts", U("invoices", "accounts"), n=5, label="invoices"),
      task="Requests to invoices succeed",
      hint="The route destination must be the Kubernetes service name.",
      symptom="Calls to `invoices` (namespace `accounts`) return 503 NR.",
      look="istioctl analyze -n accounts", cause="The route destination is `invoice`, which is not a service.",
      objective="Fix a route destination", learn="istioctl analyze")


# 22 ── missing rewrite
def _vs_rw(rw):
    r = {"match": [{"uri": {"prefix": "/inventory"}}], "route": [_to("warehouse")]}
    if rw:
        r["rewrite"] = {"uri": "/stock"}
    return _vs("warehouse", "logistics", [r])


fault("logistics", "the old inventory URL returns 404", "build-traffic-split observability-gateway",
      _one("logistics", "warehouse", behavior={"v1": {"serves": ["/stock"]}}), [_vs_rw(False)], [_vs_rw(True)],
      lambda s: _all_ok(s, "logistics", "http://warehouse.logistics/inventory", n=3, label="/inventory"),
      task="http://warehouse.logistics/inventory works by being rewritten to /stock",
      hint="Add rewrite: {uri: /stock} to the /inventory route.",
      symptom="Clients still call `/inventory` on `warehouse` (namespace `logistics`), which now only serves `/stock`.",
      look="kubectl get virtualservice warehouse -n logistics -o yaml", cause="The route forwards the old path unchanged.",
      objective="Rewrite a request path", learn="rewrite.uri")


# 23 ── subset without a DestinationRule
def _vs_nodr():
    return _vs("avatar", "gallery", [{"route": [_to("avatar", "v2")]}])


fault("gallery", "avatar routes to subsets nobody defined", "build-traffic-split backup-canary learn-sidecar", _one("gallery", "avatar", ("v1", "v2")),
      [_vs_nodr()], [_vs_nodr(), _dr("avatar", "gallery")],
      lambda s: _all_ok(s, "gallery", U("avatar", "gallery"), version="v2", label="avatar"),
      task="All avatar requests are answered by v2",
      hint="Add a DestinationRule for host avatar defining subsets v1 and v2 by the version label.",
      symptom="`avatar` (namespace `gallery`) returns 503 NR since a route to its v2 subset was applied.",
      look="kubectl get destinationrule -n gallery", cause="No DestinationRule defines subset v2.",
      objective="Define the subsets a route uses", learn="VirtualService and DestinationRule work as a pair")

BY_KEY = {f.key: f for f in FAULTS}


def chosen(slug):
    return [BY_KEY[k] for k in PLAN[slug]]


def _register(slug):
    faults = chosen(slug)

    def build(state):
        b = {"deploys": [], "services": [], "files": {}, "ns": {"istio-system": {}}}
        for f in faults:
            f.setup(b)
        world = make_world(b["deploys"], b["services"], {n: {} for n in b["ns"]})
        lines = ["Workloads and services in this cluster:"]
        lines += [f"  {k}: version {d['labels'].get('version')}" for k, d in world["deploys"].items() if not k.startswith("istio-system")]
        lines += ["", "Edit a manifest and apply it with `kubectl apply -f <file>`. Test with curl from the sleep pod of a namespace."]
        files = {n: t for n, t in b["files"].items()}
        for f in faults:
            files.setdefault(f"{f.key}.yaml", f"# manifests for namespace {f.key}\n")
        setup(state, world, files, b["ns"], readonly={"environment.txt": "\n".join(lines) + "\n"})

    LABS.register(slug, title=title_of("Service mesh", faults), ticket=ticket_of(faults, "The mesh has open incidents."),
                  setup=build, tasks=tasks_of(faults), constraints=constraints_of(faults), limitations=LIMITATIONS)


for _slug in PLAN:
    _register(_slug)


# academy series -> the faults that teach the topic in its name
TOPICS = {
    'canary': ('market', 'finder', 'members'),
    'retries': ('broker', 'banking'),
    'gateway': ('retail', 'staff', 'logistics'),
    'failover': ('atlas', 'wallet'),
}
