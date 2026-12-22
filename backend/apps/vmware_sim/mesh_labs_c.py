"""Service-mesh labs 14-20: fault injection left in production, DestinationRule TLS, port-level mTLS, Sidecar egress scope, path routing,
rewrite/redirect and traffic mirroring."""

from __future__ import annotations

from . import mesh_model as mm
from .mesh_labs import FIXES, LABS, LIMITATIONS, dedent, deploy, effective_modes, make_world, p_all, p_status, probe, service, setup
from .mesh_labs_a import SHOP_INJ, analyze_clean, blocked, note, sub


def _all_resp(src, url, check, why, n=20, **kw):
    def pred(state):
        rs, net = probe(state, src, url, n=n, **kw)
        bad = [r for r in rs if not check(r)]
        if bad:
            r = bad[0]
            return False, f"{why} (HTTP {r['code']} {r['flags']}, latency {r['latency']} ms, version {r['version'] or '-'})"
        return True, ""
    return pred


# ============================================================================================ 14. fault injection left in production

def _orders_world():
    ds = [deploy("orders", "shop", "orders", replicas=2), deploy("checkout", "shop", "checkout"), deploy("sleep", "shop", "sleep")]
    sv = [service("orders", "shop", "orders", (8080,)), service("checkout", "shop", "checkout", (8080,))]
    return make_world(ds, sv, {"shop": {}, "istio-system": {}})


VS_FAULT = dedent("""\
    apiVersion: networking.istio.io/v1
    kind: VirtualService
    metadata:
      name: orders
      namespace: shop
    spec:
      hosts:
      - orders
      http:
      - fault:
          delay:
            fixedDelay: 3s
            percentage:
              value: 100
          abort:
            httpStatus: 503
            percentage:
              value: 20
        route:
        - destination:
            host: orders
    """)


def _setup_fault(state):
    w = _orders_world()
    setup(state, w, {"routing.yaml": VS_FAULT}, SHOP_INJ,
          readonly={"environment.txt": note(w) + "\nA game day injected faults into orders last week. QA still needs a way to trigger the abort on demand: requests with the header `x-chaos: abort`.\n"})


def _fix_fault(files):
    t = dedent("""\
        apiVersion: networking.istio.io/v1
        kind: VirtualService
        metadata:
          name: orders
          namespace: shop
        spec:
          hosts:
          - orders
          http:
          - match:
            - headers:
                x-chaos:
                  exact: abort
            fault:
              abort:
                httpStatus: 503
                percentage:
                  value: 100
            route:
            - destination:
                host: orders
          - route:
            - destination:
                host: orders
        """)
    return {"files": {"routing.yaml": t}, "commands": ["kubectl apply -f routing.yaml"]}


FIXES["mesh-fault-injection-left-in-prod"] = _fix_fault
ORD = "http://orders.shop:8080/orders/1"
_ok = lambda st: _all_resp("shop/checkout", ORD, lambda r: r["code"] == 200, "a normal request failed", n=100)(st)  # noqa: E731
_fast = lambda st: _all_resp("shop/checkout", ORD, lambda r: r["code"] == 200 and r["latency"] < 500, "a normal request was slow or failed", n=20)(st)  # noqa: E731
_chaos = lambda st: _all_resp("shop/sleep", ORD, lambda r: r["code"] == 503 and r["flags"] == "FI", "QA's chaos header no longer triggers the abort", n=10,  # noqa: E731
                              headers={"x-chaos": "abort"})(st)

LABS.register(
    "mesh-fault-injection-left-in-prod",
    title="A Chaos Experiment Is Still Running in Production",
    ticket=("checkout sees every fifth call to orders fail with 503 and every successful call takes three extra seconds. A game-day fault injection "
            "was never removed from the orders VirtualService. Stop it for normal traffic, but keep the ability for QA to trigger the abort "
            "deliberately with the request header x-chaos: abort."),
    setup=_setup_fault,
    tasks=[
        ("no_aborts", "100 normal requests from checkout all succeed", "The response flag FI means the fault filter aborted the request: see `kubectl logs ... -c istio-proxy` or `curl -i`.", _ok),
        ("fast", "Normal requests are fast again (under 500 ms)", "A fault delay is added before the request goes upstream: look at the second fault in the rule.", _fast),
        ("qa", "Requests with x-chaos: abort still get the injected 503 (flag FI)", "Scope a fault with a match on the header instead of deleting the capability.", _chaos),
        ("all", "Normal traffic is healthy and the QA switch works", "Rule order matters: the first matching rule wins.", lambda st: p_all(_ok, _fast, _chaos)(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS + ["Fault injection: abort and delay with a percentage, as an Envoy fault filter would; a delay is added before the router filter and is not counted against the route timeout."],
)


# ============================================================================================ 15. DestinationRule TLS mode conflicts

def _tls_world():
    ds = [deploy("orders", "shop", "orders", replicas=2), deploy("payments", "shop", "payments", replicas=2), deploy("sleep", "shop", "sleep"),
          deploy("ledger", "data", "ledger", inject=False), deploy("netcheck", "scratch", "netcheck")]
    sv = [service("orders", "shop", "orders", (8080,)), service("payments", "shop", "payments", (8080,)), service("ledger", "data", "ledger", (8080,))]
    return make_world(ds, sv, {"shop": {}, "data": {}, "scratch": {}, "istio-system": {}})


SEC_TLS = dedent("""\
    apiVersion: security.istio.io/v1
    kind: PeerAuthentication
    metadata:
      name: default
      namespace: shop
    spec:
      mtls:
        mode: STRICT
    """)
DR_TLS = dedent("""\
    apiVersion: networking.istio.io/v1
    kind: DestinationRule
    metadata:
      name: payments
      namespace: shop
    spec:
      host: payments
      trafficPolicy:
        tls:
          mode: DISABLE
    ---
    apiVersion: networking.istio.io/v1
    kind: DestinationRule
    metadata:
      name: ledger
      namespace: shop
    spec:
      host: ledger.data.svc.cluster.local
      trafficPolicy:
        tls:
          mode: ISTIO_MUTUAL
    """)


def _setup_tls(state):
    w = _tls_world()
    setup(state, w, {"security.yaml": SEC_TLS, "dr.yaml": DR_TLS}, SHOP_INJ,
          readonly={"environment.txt": note(w) + "\nNamespace data is not part of the mesh (ledger has no sidecar). Namespace shop is STRICT and must stay STRICT.\n"})


def _fix_tls(files):
    t = sub(files["dr.yaml"], "mode: DISABLE", "mode: ISTIO_MUTUAL")
    parts = t.split("---")
    parts[1] = parts[1].replace("mode: ISTIO_MUTUAL", "mode: DISABLE")
    return {"files": {"dr.yaml": "---".join(parts)}, "commands": ["kubectl apply -f dr.yaml"]}


FIXES["mesh-destinationrule-tls-mode-conflict"] = _fix_tls
_pay_ok = lambda st: _all_resp("shop/sleep", "http://payments.shop:8080/pay", lambda r: r["code"] == 200 and r["mtls"] is True,  # noqa: E731
                               "calls to payments must succeed over mutual TLS", n=5)(st)
_led_ok = lambda st: _all_resp("shop/sleep", "http://ledger.data:8080/entries", lambda r: r["code"] == 200 and r["mtls"] is False,  # noqa: E731
                               "calls to ledger (no sidecar) must succeed in plaintext", n=5)(st)


def _strict_kept(state):
    bad = {r: m for r, m in effective_modes(state, ["shop/payments", "shop/orders"]).items() if any(v != "STRICT" for v in m.values())}
    if bad:
        return False, f"mTLS is no longer STRICT for {', '.join(bad)}: the namespace must stay STRICT"
    return blocked("scratch/netcheck", "http://payments.shop:8080/pay", "plaintext from a non-mesh pod")(state)


LABS.register(
    "mesh-destinationrule-tls-mode-conflict",
    title="Two Copy-Pasted DestinationRules Break mTLS in Both Directions",
    ticket=("After the migration the call from the shop to payments fails with 503 UC and the call to the ledger (a database proxy outside the mesh) fails with 503 UF. "
            "Two DestinationRules carry the wrong client TLS mode: one was copied from a plaintext legacy setup, the other from a mesh-internal one. "
            "Fix both without making the shop namespace less strict."),
    setup=_setup_tls,
    tasks=[
        ("payments", "sleep reaches payments, and the connection is mutual TLS", "The DestinationRule decides how the CLIENT sidecar originates TLS; STRICT on the server side needs mTLS from the client.", _pay_ok),
        ("ledger", "sleep reaches ledger (no sidecar) in plaintext", "ISTIO_MUTUAL cannot be terminated by a pod that has no sidecar.", _led_ok),
        ("strict", "payments and orders are still STRICT and a non-mesh client is rejected", "Auto mTLS makes an explicit tls mode unnecessary for in-mesh destinations.", _strict_kept),
        ("all", "Both calls work and the namespace is still STRICT", "`kubectl get dr -n shop -o yaml` shows both rules.", lambda st: p_all(_pay_ok, _led_ok, _strict_kept)(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)


# ============================================================================================ 16. port-level mTLS for the metrics port

def _port_world():
    ds = [deploy("orders", "shop", "orders", replicas=2), deploy("payments", "shop", "payments", replicas=2), deploy("sleep", "shop", "sleep"),
          deploy("prometheus", "monitoring", "prometheus", inject=False), deploy("netcheck", "scratch", "netcheck")]
    sv = [service("orders", "shop", "orders", (8080,)), service("payments", "shop", "payments", (8080, 9090))]
    return make_world(ds, sv, {"shop": {}, "monitoring": {}, "scratch": {}, "istio-system": {}})


SEC_PORT = dedent("""\
    apiVersion: security.istio.io/v1
    kind: PeerAuthentication
    metadata:
      name: default
      namespace: shop
    spec:
      mtls:
        mode: STRICT
    """)


def _setup_port(state):
    w = _port_world()
    setup(state, w, {"security.yaml": SEC_PORT}, SHOP_INJ,
          readonly={"environment.txt": note(w) + "\nprometheus (namespace monitoring, no sidecar) scrapes payments on port 9090 (metrics). Application traffic is on 8080 and must stay STRICT.\n"})


def _fix_port(files):
    extra = dedent("""\
        ---
        apiVersion: security.istio.io/v1
        kind: PeerAuthentication
        metadata:
          name: payments-metrics
          namespace: shop
        spec:
          selector:
            matchLabels:
              app: payments
          mtls:
            mode: STRICT
          portLevelMtls:
            9090:
              mode: PERMISSIVE
        """)
    return {"files": {"security.yaml": files["security.yaml"] + extra}, "commands": ["kubectl apply -f security.yaml"]}


FIXES["mesh-peerauth-port-level-metrics-scrape"] = _fix_port
_scrape = lambda st: p_status("monitoring/prometheus", "http://payments.shop:9090/metrics", label="prometheus -> payments:9090")(st)  # noqa: E731


def _app_port_strict(state):
    ok, why = blocked("scratch/netcheck", "http://payments.shop:8080/pay", "plaintext to 8080")(state)
    if not ok:
        return False, why
    ok, why = p_status("shop/sleep", "http://payments.shop:8080/pay", label="sleep -> payments:8080")(state)
    if not ok:
        return False, why
    modes = effective_modes(state, ["shop/payments"], 8080)
    return all(v == "STRICT" for m in modes.values() for v in m.values()), "payments must be STRICT on 8080 (application traffic)"


def _others_strict(state):
    modes = effective_modes(state, ["shop/orders"])
    return all(v == "STRICT" for m in modes.values() for v in m.values()), "orders must stay STRICT on every port: only the metrics port of payments may be relaxed"


LABS.register(
    "mesh-peerauth-port-level-metrics-scrape",
    title="Prometheus Cannot Scrape payments Because the Namespace Is STRICT",
    ticket=("Since the shop namespace went STRICT, Prometheus (outside the mesh, no sidecar) gets `Connection reset by peer` when it scrapes payments on 9090. "
            "Make the metrics port scrapeable without making payments or any other workload accept plaintext on its application port."),
    setup=_setup_port,
    tasks=[
        ("scrape", "prometheus reaches payments:9090", "mTLS mode can be set per port on a PeerAuthentication that selects the workload (portLevelMtls).", _scrape),
        ("app_strict", "payments:8080 stays STRICT for non-mesh clients and works for mesh clients", "Do not relax the whole namespace or the whole workload.", _app_port_strict),
        ("others", "Other workloads (orders) keep STRICT on all ports", "A namespace-wide PERMISSIVE would let a plaintext client reach everything.", _others_strict),
        ("all", "The metrics port is scrapeable, everything else is STRICT", "`istioctl analyze -n shop` should stay clean.", lambda st: p_all(_scrape, _app_port_strict, _others_strict)(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)


# ============================================================================================ 17. Sidecar egress scope

def _scope_world():
    ds = [deploy("orders", "shop", "orders", replicas=2), deploy("sleep", "shop", "sleep"), deploy("payments", "billing", "payments"),
          deploy("ratings", "other", "ratings")]
    sv = [service("orders", "shop", "orders", (8080,)), service("payments", "billing", "payments", (8080,)), service("ratings", "other", "ratings", (8080,))]
    return make_world(ds, sv, {"shop": {}, "billing": {}, "other": {}, "istio-system": {}})


SIDECAR17 = dedent("""\
    apiVersion: networking.istio.io/v1
    kind: Sidecar
    metadata:
      name: default
      namespace: shop
    spec:
      egress:
      - hosts:
        - "./*"
        - "istio-system/*"
    """)
CFG17 = dedent("""\
    apiVersion: install.istio.io/v1alpha1
    kind: IstioOperator
    spec:
      meshConfig:
        outboundTrafficPolicy:
          mode: REGISTRY_ONLY
    """)


def _setup_scope(state):
    w = _scope_world()
    setup(state, w, {"sidecar.yaml": SIDECAR17, "mesh-config.yaml": CFG17}, {"shop": {"istio-injection": "enabled"}, "billing": {"istio-injection": "enabled"},
                                                                          "other": {"istio-injection": "enabled"}}, outbound="REGISTRY_ONLY",
          readonly={"environment.txt": note(w) + "\nEgress policy is REGISTRY_ONLY. shop workloads must reach payments in namespace billing and nothing else outside shop (least privilege).\n"})


def _fix_scope(files):
    t = sub(files["sidecar.yaml"], '    - "istio-system/*"\n', '    - "istio-system/*"\n    - "billing/payments.billing.svc.cluster.local"\n')
    return {"files": {"sidecar.yaml": t}, "commands": ["kubectl apply -f sidecar.yaml"]}


FIXES["mesh-sidecar-egress-scope-too-narrow"] = _fix_scope
_pay_reach = lambda st: _all_resp("shop/sleep", "http://payments.billing:8080/pay", lambda r: r["code"] == 200, "payments.billing is not reachable from shop", n=3)(st)  # noqa: E731
_other_blocked = lambda st: _all_resp("shop/sleep", "http://ratings.other:8080/ratings/1", lambda r: r["code"] in (502, 503, 404, 0),  # noqa: E731
                                      "ratings.other became reachable: the Sidecar scope must stay least-privilege", n=3)(st)
_own_ns = lambda st: p_status("shop/sleep", "http://orders.shop:8080/orders/1", label="sleep -> orders")(st)  # noqa: E731

LABS.register(
    "mesh-sidecar-egress-scope-too-narrow",
    title="orders Cannot Call the billing Namespace After the Sidecar Scope Was Narrowed",
    ticket=("To cut proxy memory, a Sidecar resource limited what the shop workloads can see. Now every call to payments.billing returns 502 (BlackHoleCluster) "
            "since egress is REGISTRY_ONLY. shop must reach payments in billing again, but nothing else outside its own namespace "
            "(ratings in namespace other stays off limits)."),
    setup=_setup_scope,
    tasks=[
        ("billing", "sleep reaches payments.billing:8080", "The 502 means the proxy has no cluster for that host: check what the Sidecar egress hosts list contains.", _pay_reach),
        ("least", "ratings.other stays unreachable", "Egress hosts are written namespace/host; `*/*` would re-open everything.", _other_blocked),
        ("own", "Calls inside shop still work", "The ./* entry covers the own namespace.", _own_ns),
        ("all", "billing reachable, other not, own namespace fine", "Prefer the exact host over a namespace wildcard.", lambda st: p_all(_pay_reach, _other_blocked, _own_ns)(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)


# ============================================================================================ 18. path routing: prefix, regex, order

def _path_world():
    ds = [deploy("edge", "shop", "edge", "web"), deploy("api-v1", "shop", "api", "v1", 2), deploy("api-v2", "shop", "api", "v2", 2), deploy("sleep", "shop", "sleep")]
    sv = [service("edge", "shop", "edge", (8080,)), service("api", "shop", "api", (8080,))]
    return make_world(ds, sv, {"shop": {}, "istio-system": {}})


VS_PATH = dedent("""\
    apiVersion: networking.istio.io/v1
    kind: VirtualService
    metadata:
      name: edge
      namespace: shop
    spec:
      hosts:
      - edge
      http:
      - match:
        - uri:
            prefix: /api
        route:
        - destination:
            host: api
            subset: v1
      - match:
        - uri:
            regex: /api/v2
        route:
        - destination:
            host: api
            subset: v2
      - route:
        - destination:
            host: edge
    ---
    apiVersion: networking.istio.io/v1
    kind: DestinationRule
    metadata:
      name: api
      namespace: shop
    spec:
      host: api
      subsets:
      - name: v1
        labels:
          version: v1
      - name: v2
        labels:
          version: v2
    """)


def _setup_path(state):
    w = _path_world()
    setup(state, w, {"routing.yaml": VS_PATH}, SHOP_INJ,
          readonly={"environment.txt": note(w) + "\nIntent: /api/v2 and everything below it -> api v2; any other path below /api -> api v1; every other path -> the edge web app.\n"})


def _fix_path(files):
    t = dedent("""\
        apiVersion: networking.istio.io/v1
        kind: VirtualService
        metadata:
          name: edge
          namespace: shop
        spec:
          hosts:
          - edge
          http:
          - match:
            - uri:
                prefix: /api/v2
            route:
            - destination:
                host: api
                subset: v2
          - match:
            - uri:
                prefix: /api
            route:
            - destination:
                host: api
                subset: v1
          - route:
            - destination:
                host: edge
        """)
    return {"files": {"routing.yaml": t + "---" + files["routing.yaml"].split("---", 1)[1]}, "commands": ["kubectl apply -f routing.yaml"]}


FIXES["mesh-virtualservice-uri-prefix-order"] = _fix_path
E = "http://edge.shop:8080"


def _paths(paths, version, label):
    def pred(state):
        for p in paths:
            rs, _ = probe(state, "shop/sleep", E + p, n=4)
            bad = [r for r in rs if not (r["code"] == 200 and r["version"] == version)]
            if bad:
                r = bad[0]
                return False, f"GET {p}: expected {label} (version {version}), got HTTP {r['code']} {r['flags']} from version {r['version'] or '-'}"
        return True, ""
    return pred


_v2 = _paths(["/api/v2/users", "/api/v2"], "v2", "api v2")
_v1 = _paths(["/api/users", "/api/v1/users"], "v1", "api v1")
_web = _paths(["/", "/health"], "web", "the edge web app")

LABS.register(
    "mesh-virtualservice-uri-prefix-order",
    title="/api/v2 Calls Land on v1: Rule Order and a Regex That Never Matches",
    ticket=("The new v2 API is deployed but nobody reaches it: /api/v2/... requests are answered by v1. The edge VirtualService has the catch-all /api rule first "
            "and the v2 rule uses a regex. Required: /api/v2 and everything under it -> v2, any other /api path -> v1, anything else -> the edge web app."),
    setup=_setup_path,
    tasks=[
        ("v2", "GET /api/v2/users and GET /api/v2 reach api v2", "Rules are evaluated top to bottom; a regex must match the WHOLE path.", _v2),
        ("v1", "GET /api/users and /api/v1/users still reach api v1", "A prefix match covers everything below the prefix.", _v1),
        ("web", "GET / and /health reach the edge web app", "The last rule without a match is the default.", _web),
        ("all", "All three routes work", "`istioctl analyze -n shop` shows nothing unreachable.", lambda st: p_all(_v2, _v1, _web, analyze_clean("shop", ("IST0130", "IST0101")))(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)


# ============================================================================================ 19. rewrite and redirect

def _rewrite_world():
    ds = [deploy("inventory", "shop", "inventory", replicas=2, behavior={"serves": ["/stock"]}), deploy("sleep", "shop", "sleep")]
    sv = [service("inventory", "shop", "inventory", (8080,))]
    return make_world(ds, sv, {"shop": {}, "istio-system": {}})


VS_RW = dedent("""\
    apiVersion: networking.istio.io/v1
    kind: VirtualService
    metadata:
      name: inventory
      namespace: shop
    spec:
      hosts:
      - inventory
      http:
      - match:
        - uri:
            prefix: /api/inventory
        route:
        - destination:
            host: inventory
      - route:
        - destination:
            host: inventory
    """)


def _setup_rw(state):
    w = _rewrite_world()
    setup(state, w, {"routing.yaml": VS_RW}, SHOP_INJ,
          readonly={"environment.txt": note(w) + "\nThe inventory application only serves paths under /stock. Public API path: /api/inventory/... The old public path /inventory must redirect (301) to /api/inventory.\n"})


def _fix_rw(files):
    t = dedent("""\
        apiVersion: networking.istio.io/v1
        kind: VirtualService
        metadata:
          name: inventory
          namespace: shop
        spec:
          hosts:
          - inventory
          http:
          - match:
            - uri:
                exact: /inventory
            redirect:
              uri: /api/inventory
              redirectCode: 301
          - match:
            - uri:
                prefix: /api/inventory
            rewrite:
              uri: /stock
            route:
            - destination:
                host: inventory
          - route:
            - destination:
                host: inventory
        """)
    return {"files": {"routing.yaml": t}, "commands": ["kubectl apply -f routing.yaml"]}


FIXES["mesh-virtualservice-rewrite-redirect"] = _fix_rw
INV = "http://inventory.shop:8080"
_rw_ok = lambda st: _all_resp("shop/sleep", INV + "/api/inventory/items", lambda r: r["code"] == 200 and "inventory" in r["body"],  # noqa: E731
                              "GET /api/inventory/items must reach the application as /stock/items", n=4)(st)
_redir_ok = lambda st: _all_resp("shop/sleep", INV + "/inventory", lambda r: r["code"] == 301 and "/api/inventory" in r["headers"].get("location", ""),  # noqa: E731
                                 "GET /inventory must answer 301 with a Location pointing to /api/inventory", n=2)(st)
_internal_ok = lambda st: _all_resp("shop/sleep", INV + "/stock/items", lambda r: r["code"] == 200, "internal callers of /stock/... must keep working", n=2)(st)  # noqa: E731

LABS.register(
    "mesh-virtualservice-rewrite-redirect",
    title="The Public Inventory API Path Returns 404 From the Application",
    ticket=("The public API path is /api/inventory/..., but the application only serves /stock/.... The mesh routes /api/inventory to the application unchanged, "
            "so every call returns 404 from the app. Make the public path work by rewriting it, make the old path /inventory answer a permanent redirect "
            "to /api/inventory, and keep internal callers of /stock working."),
    setup=_setup_rw,
    tasks=[
        ("rewrite", "GET /api/inventory/items reaches the application and returns 200", "The 404 body comes from the app: it never sees a /stock path. A VirtualService route can rewrite the URI prefix.", _rw_ok),
        ("redirect", "GET /inventory answers 301 with Location /api/inventory", "curl -i shows the Location header; redirect is a route action instead of a destination.", _redir_ok),
        ("internal", "GET /stock/items from internal callers still returns 200", "Keep a final rule without match conditions.", _internal_ok),
        ("all", "Rewrite, redirect and the default route all work", "Check the three URLs with `curl -i`.", lambda st: p_all(_rw_ok, _redir_ok, _internal_ok)(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS + ["Rewrite replaces the matched URI prefix; redirect replaces the whole path with redirect.uri (no wildcard capture), as Envoy does."],
)


# ============================================================================================ 20. mirroring

def _mirror_world():
    ds = [deploy("reviews-v1", "shop", "reviews", "v1", 2), deploy("reviews-v3", "shop", "reviews", "v3", 1), deploy("sleep", "shop", "sleep")]
    sv = [service("reviews", "shop", "reviews", (9080,))]
    return make_world(ds, sv, {"shop": {}, "istio-system": {}})


VS_MIRROR = dedent("""\
    apiVersion: networking.istio.io/v1
    kind: VirtualService
    metadata:
      name: reviews
      namespace: shop
    spec:
      hosts:
      - reviews
      http:
      - route:
        - destination:
            host: reviews
            subset: v1
        mirror:
          host: reviews
          subset: v3
        mirrorPercentage:
          value: 5
    ---
    apiVersion: networking.istio.io/v1
    kind: DestinationRule
    metadata:
      name: reviews
      namespace: shop
    spec:
      host: reviews
      subsets:
      - name: v1
        labels:
          version: v1
      - name: v3
        labels:
          version: v-3
    """)


def _setup_mirror(state):
    w = _mirror_world()
    setup(state, w, {"routing.yaml": VS_MIRROR}, SHOP_INJ,
          readonly={"environment.txt": note(w) + "\nreviews v3 is a release candidate. Goal: copy half of the production traffic to v3 (shadow) while every user keeps getting v1 answers.\n"})


def _fix_mirror(files):
    t = sub(files["routing.yaml"], "version: v-3", "version: v3")
    t = sub(t, "value: 5\n", "value: 50\n")
    return {"files": {"routing.yaml": t}, "commands": ["kubectl apply -f routing.yaml"]}


FIXES["mesh-mirror-shadow-traffic"] = _fix_mirror
RV = "http://reviews.shop:9080/reviews/1"


def _shadow_share(lo, hi):
    def pred(state):
        rs, net = probe(state, "shop/sleep", RV, n=100)
        got = sum(v for k, v in net.mirrored.items() if k.endswith("/v3"))
        return lo <= got <= hi, f"the v3 shadow received {got} of 100 mirrored requests (expected {lo}-{hi})"
    return pred


def _users_unaffected(state):
    rs, _ = probe(state, "shop/sleep", RV, n=50)
    bad = [r for r in rs if not (r["code"] == 200 and r["version"] == "v1")]
    return not bad, "every user request must be answered by v1: v3 receives copies only"


def _mirror_target_exists(state):
    out = [l for l in mm.analyze(state, "shop") if "IST0101" in l or "IST0173" in l]
    return not out, "istioctl analyze still reports: " + (out[0] if out else "")


LABS.register(
    "mesh-mirror-shadow-traffic",
    title="The Shadow Copy of Traffic Never Reaches the v3 Release Candidate",
    ticket=("The team wants half of the production requests copied to reviews v3 to compare behaviour before release, with users still served by v1. "
            "The VirtualService has a mirror section, but v3's logs stay empty. Fix the mirroring so that about 50% of requests are mirrored to v3 and users are unaffected."),
    setup=_setup_mirror,
    tasks=[
        ("exists", "The mirror destination (subset v3) selects a pod", "`istioctl analyze -n shop` and `istioctl proxy-config endpoints` show a subset with no endpoints; mirrors to an empty cluster silently do nothing.", _mirror_target_exists),
        ("shadow", "About 50% of requests are copied to v3 (40-60 of 100)", "mirrorPercentage is a percentage of requests.", _shadow_share(40, 60)),
        ("users", "Users still get v1 answers only", "A mirror is fire-and-forget: its response is discarded. A weighted route to v3 would change what users see.", _users_unaffected),
        ("all", "Shadow traffic at about 50% and users unaffected", "Count with `curl --count 100`.", lambda st: p_all(_mirror_target_exists, _shadow_share(40, 60), _users_unaffected)(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS + ["Mirrored requests are counted per deployment/version at the shadow; their responses are discarded and their latency is not added to the user's request."],
)
