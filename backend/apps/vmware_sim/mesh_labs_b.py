"""Service-mesh labs 7-13: authorization details, egress, ingress gateway, timeouts, outlier detection, retry storms, circuit breaking."""

from __future__ import annotations

from . import mesh_model as mm
from . import mesh_traffic as mt
from .mesh_labs import FIXES, LABS, LIMITATIONS, dedent, deploy, make_world, p_all, p_status, probe, service, setup
from .mesh_labs_a import SHOP_INJ, _reviews_world, analyze_clean, blocked, note, sub


def _chain_world(**beh):
    ds = [deploy("productpage", "shop", "productpage", calls=[{"host": "reviews", "port": 9080, "path": "/reviews/1"}]),
          deploy("reviews", "shop", "reviews", "v1", beh.get("reviews_replicas", 2), behavior=beh.get("reviews"),
                 calls=beh.get("reviews_calls", [])),
          deploy("sleep", "shop", "sleep")]
    sv = [service("productpage", "shop", "productpage", (9080,)), service("reviews", "shop", "reviews", (9080,))]
    if "ratings" in beh:
        ds.append(deploy("ratings", "shop", "ratings", "v1", 2, behavior=beh["ratings"]))
        sv.append(service("ratings", "shop", "ratings", (9080,)))
    return make_world(ds, sv, {"shop": {}, "istio-system": {}})


# ============================================================================================ 7. principal and path

AUTHZ7 = dedent("""\
    apiVersion: security.istio.io/v1
    kind: AuthorizationPolicy
    metadata:
      name: reviews-viewer
      namespace: shop
    spec:
      selector:
        matchLabels:
          app: reviews
      action: ALLOW
      rules:
      - from:
        - source:
            principals: ["cluster.local/ns/shop/sa/productpage-sa"]
        to:
        - operation:
            methods: ["GET"]
            paths: ["/reviews"]
    """)


def _setup7(state):
    w = _chain_world()
    setup(state, w, {"authz.yaml": AUTHZ7}, SHOP_INJ, readonly={"environment.txt": note(w) + "\nIntent: only productpage may GET /reviews/* on reviews.\n"})


FIXES["mesh-authz-missing-source-principal"] = lambda files: {"files": {"authz.yaml": sub(sub(files["authz.yaml"], "sa/productpage-sa", "sa/productpage"), 'paths: ["/reviews"]', 'paths: ["/reviews/*"]')},
                                                              "commands": ["kubectl apply -f authz.yaml"]}

R7 = "http://reviews.shop:9080/reviews/1"
LABS.register(
    "mesh-authz-missing-source-principal",
    title="productpage Is Denied by reviews: Principal and Path Do Not Match",
    ticket=("After the AuthorizationPolicy reviews-viewer went live the product page shows no reviews (HTTP 403 `RBAC: access denied`). Only productpage may read "
            "reviews, and only GET /reviews/*. Fix the policy without letting anyone else in."),
    setup=_setup7,
    tasks=[
        ("page", "The product page works (sleep -> productpage -> reviews, HTTP 200)", "A source principal is `cluster.local/ns/<namespace>/sa/<serviceAccount>`; compare with `kubectl get pod ... -o yaml`.",
         p_status("shop/sleep", "http://productpage.shop:9080/productpage", label="page flow")),
        ("others_denied", "Other callers (sleep) are still denied by reviews", "An empty `rules: [{}]` allows everything; do not use it.", p_status("shop/sleep", R7, want=403, label="sleep -> reviews")),
        ("method_denied", "productpage can GET but not POST /reviews/1", "Operations restrict methods and paths; `/reviews/*` is a prefix match.",
         lambda st: p_all(p_status("shop/productpage", R7, label="productpage GET"), p_status("shop/productpage", R7, want=403, method="POST", label="productpage POST"))(st)),
        ("all", "Page works, nobody else gets in, only GET is allowed", "Re-run every probe.",
         lambda st: p_all(p_status("shop/sleep", "http://productpage.shop:9080/productpage"), p_status("shop/sleep", R7, want=403),
                          p_status("shop/productpage", R7, want=403, method="POST"), p_status("shop/productpage", R7))(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)


# ============================================================================================ 8. egress

SE8 = dedent("""\
    apiVersion: networking.istio.io/v1
    kind: ServiceEntry
    metadata:
      name: partner-api
      namespace: shop
    spec:
      hosts:
      - api.partner.exmaple
      location: MESH_EXTERNAL
      resolution: DNS
      ports:
      - number: 80
        name: http
        protocol: HTTP
    """)
MESHCFG = dedent("""\
    apiVersion: install.istio.io/v1alpha1
    kind: IstioOperator
    spec:
      meshConfig:
        outboundTrafficPolicy:
          mode: REGISTRY_ONLY
    """)


def _setup8(state):
    ds = [deploy("sleep", "shop", "sleep"), deploy("payments", "shop", "payments")]
    w = make_world(ds, [service("payments", "shop", "payments", (8080,))], {"shop": {}, "istio-system": {}})
    setup(state, w, {"egress.yaml": SE8, "mesh-config.yaml": MESHCFG}, SHOP_INJ, outbound="REGISTRY_ONLY",
          readonly={"environment.txt": note(w) + "\nSecurity posture: outboundTrafficPolicy is REGISTRY_ONLY (only registered hosts may be called). "
                                                 "The payments team must call http://api.partner.example/ and nothing else outside the cluster.\n"})


FIXES["mesh-serviceentry-missing-egress"] = lambda files: {"files": {"egress.yaml": sub(files["egress.yaml"], "api.partner.exmaple", "api.partner.example")},
                                                           "commands": ["kubectl apply -f egress.yaml"]}


def _se_specific(state):
    bad = [o["metadata"]["name"] for o in mt.Net(state).of("ServiceEntry") if any("*" in h for h in o["spec"].get("hosts", []))]
    return not bad, f"ServiceEntry {', '.join(bad)} uses a wildcard host: register only the partner API"


LABS.register(
    "mesh-serviceentry-missing-egress",
    title="The Partner API Is Blocked: REGISTRY_ONLY and a ServiceEntry Typo",
    ticket=("Calls from the mesh to http://api.partner.example/ fail with 502 since egress was locked to REGISTRY_ONLY. A ServiceEntry exists but the call still "
            "fails. Make the partner API reachable, keep every other external host blocked, and do not weaken the mesh-wide egress policy."),
    setup=_setup8,
    tasks=[
        ("partner_ok", "sleep reaches http://api.partner.example/ (HTTP 200)", "`kubectl get serviceentry -n shop -o yaml` and compare the host character by character.",
         p_status("shop/sleep", "http://api.partner.example/v1/rates", label="sleep -> api.partner.example")),
        ("others_blocked", "Any other external host is still blocked (HTTP 502, BlackHoleCluster)", "ALLOW_ANY or a wildcard host is not a fix.",
         p_status("shop/sleep", "http://unregistered.example.net/", want=502, label="sleep -> unregistered host")),
        ("narrow", "Only the partner host is registered and the policy is still REGISTRY_ONLY", "Look at `istioctl install -f mesh-config.yaml` and your ServiceEntry.",
         lambda st: p_all(_se_specific, lambda s: (s["meshconfig"]["outbound"] == "REGISTRY_ONLY", "outboundTrafficPolicy is no longer REGISTRY_ONLY"))(st)),
        ("all", "Partner reachable, others blocked, policy intact", "Re-run the probes.",
         lambda st: p_all(p_status("shop/sleep", "http://api.partner.example/v1/rates"), p_status("shop/sleep", "http://unregistered.example.net/", want=502),
                          _se_specific, lambda s: (s["meshconfig"]["outbound"] == "REGISTRY_ONLY", "policy changed"))(st)),
    ],
    constraints=[lambda s: (s["meshconfig"]["outbound"] == "REGISTRY_ONLY", "outboundTrafficPolicy must stay REGISTRY_ONLY")],
    limitations=LIMITATIONS,
)


# ============================================================================================ 9. gateway

GW9 = dedent("""\
    apiVersion: networking.istio.io/v1
    kind: Gateway
    metadata:
      name: shop-gateway
      namespace: shop
    spec:
      selector:
        istio: ingress
      servers:
      - port:
          number: 8080
          name: http
          protocol: HTTP
        hosts:
        - "*.example.org"
    ---
    apiVersion: networking.istio.io/v1
    kind: VirtualService
    metadata:
      name: shop
      namespace: shop
    spec:
      hosts:
      - shop.example.com
      http:
      - match:
        - uri:
            prefix: /productpage
        route:
        - destination:
            host: productpage
            port:
              number: 9080
    """)


def _setup9(state):
    ds = [deploy("productpage", "shop", "productpage"), deploy("sleep", "shop", "sleep")]
    w = make_world(ds, [service("productpage", "shop", "productpage", (9080,))], {"shop": {}, "istio-system": {}})
    setup(state, w, {"gateway.yaml": GW9}, SHOP_INJ, readonly={"environment.txt": note(w) + "\nIngress: Service istio-ingressgateway (istio-system) exposes 80 and 443; its pods are labelled istio=ingressgateway. "
                                                                                              "Public name: shop.example.com, plain HTTP on 80.\n"})


def _fix9(files):
    t = sub(files["gateway.yaml"], "istio: ingress\n", "istio: ingressgateway\n")
    t = sub(t, "number: 8080", "number: 80")
    t = sub(t, '- "*.example.org"', "- shop.example.com")
    t = sub(t, "  hosts:\n  - shop.example.com\n  http:", "  hosts:\n  - shop.example.com\n  gateways:\n  - shop-gateway\n  http:")
    return {"files": {"gateway.yaml": t}, "commands": ["kubectl apply -f gateway.yaml"]}


FIXES["mesh-gateway-selector-no-match"] = _fix9


def _gw(host, want, path="/productpage", label=""):
    return p_status("shop/sleep", f"http://{host}{path}", want=want, headers={"Host": host}, via_gateway=True, label=label or f"ingress Host: {host}")


def _listener(state):
    rs, _ = probe(state, "shop/sleep", "http://anything.example.net/", headers={"Host": "anything.example.net"}, via_gateway=True)
    return rs[0]["exit"] == 0, "nothing listens on port 80 of the ingress gateway for this gateway configuration (connection refused)"


LABS.register(
    "mesh-gateway-selector-no-match",
    title="shop.example.com Does Not Reach the Mesh: Gateway Selector, Port and Host",
    ticket=("curl to the ingress gateway for shop.example.com is refused or gets 404. The Gateway and VirtualService were written by different people. "
            "Make http://shop.example.com/productpage work on port 80 through the istio-ingressgateway, and keep unknown hosts at 404."),
    setup=_setup9,
    tasks=[
        ("listener", "The ingress gateway answers on port 80 (no connection refused)", "A Gateway only configures pods its selector matches; `istioctl analyze -n shop` says if none do.", _listener),
        ("served", "Host: shop.example.com /productpage returns HTTP 200", "The gateway server host, the VirtualService host and its `gateways` binding must all line up.", _gw("shop.example.com", 200)),
        ("others_404", "Another host (other.example.com) returns 404", "Do not use a catch-all host.", _gw("other.example.com", 404)),
        ("all", "Served, unknown hosts 404, and istioctl analyze reports no gateway problem", "Run `istioctl analyze -n shop`.",
         lambda st: p_all(_gw("shop.example.com", 200), _gw("other.example.com", 404), analyze_clean("shop", ("IST0101", "IST0132", "IST0162")))(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)


# ============================================================================================ 10. timeout shorter than backend

VS10 = dedent("""\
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
        timeout: 1s
        retries:
          attempts: 5
          perTryTimeout: 500ms
          retryOn: 5xx
    """)


def _setup10(state):
    w = _chain_world(reviews={"latency_ms": 1500})
    setup(state, w, {"routing.yaml": VS10}, SHOP_INJ, readonly={"environment.txt": note(w) + "\nreviews takes about 1.5 seconds to answer (it renders a large page). Its owners accept up to 3 seconds end to end.\n"})


FIXES["mesh-timeout-shorter-than-backend"] = lambda files: {"files": {"routing.yaml": sub(sub(sub(files["routing.yaml"], "timeout: 1s", "timeout: 3s"), "attempts: 5", "attempts: 1"), "perTryTimeout: 500ms", "perTryTimeout: 2s")},
                                                            "commands": ["kubectl apply -f routing.yaml"]}


def _no_amp(state):
    rs, net = probe(state, "shop/sleep", R10, n=20)
    hits = net.hits.get("reviews", 0)
    return hits <= 1.2 * 20, f"reviews received {hits} requests for 20 calls: retries multiply the load of an already slow backend"


R10 = "http://reviews.shop:9080/reviews/1"
LABS.register(
    "mesh-timeout-shorter-than-backend",
    title="Every Review Call Times Out (504) and Retries Pile Up",
    ticket=("The product page shows `upstream request timeout`. reviews needs about 1.5 s, but the route allows 1 s and retries five times, so each page view hits "
            "reviews up to six times. Make calls succeed within the 3 s budget and stop the retry amplification."),
    setup=_setup10,
    tasks=[
        ("succeeds", "20 calls to reviews all succeed (HTTP 200)", "`UT` / 504 means the proxy gave up waiting; compare the route timeout with the backend's latency.", p_status("shop/sleep", R10, n=20, label="sleep -> reviews")),
        ("no_amp", "reviews receives at most 1.2 requests per call", "perTryTimeout and retry attempts decide how often a slow backend is hit again.", _no_amp),
        ("page", "The product page works end to end", "productpage calls reviews through the same route.", p_status("shop/sleep", "http://productpage.shop:9080/productpage", label="page")),
        ("all", "Calls succeed, no amplification, page works", "Re-run all probes.",
         lambda st: p_all(p_status("shop/sleep", R10, n=20), _no_amp, p_status("shop/sleep", "http://productpage.shop:9080/productpage"))(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)


# ============================================================================================ 11. outlier detection

DR11 = dedent("""\
    apiVersion: networking.istio.io/v1
    kind: DestinationRule
    metadata:
      name: ratings
      namespace: shop
    spec:
      host: ratings
      trafficPolicy:
        outlierDetection:
          consecutive5xxErrors: 1
          interval: 10s
          baseEjectionTime: 5m
          maxEjectionPercent: 100
    """)


def _ratings_world():
    ds = [deploy("ratings", "shop", "ratings", "v1", 3, behavior={"bad_idx": [0], "fail_at": [6]}), deploy("sleep", "shop", "sleep")]
    return make_world(ds, [service("ratings", "shop", "ratings", (9080,))], {"shop": {}, "istio-system": {}})


def _setup11(state):
    w = _ratings_world()
    setup(state, w, {"outlier.yaml": DR11}, SHOP_INJ, readonly={"environment.txt": note(w) + "\nratings has 3 pods: ratings pod #1 is broken (always 503); the other two each fail ONE request at some point (a transient error).\n"})


FIXES["mesh-outlier-detection-too-sensitive"] = lambda files: {"files": {"outlier.yaml": sub(sub(files["outlier.yaml"], "consecutive5xxErrors: 1", "consecutive5xxErrors: 5"), "maxEjectionPercent: 100", "maxEjectionPercent: 50")},
                                                               "commands": ["kubectl apply -f outlier.yaml"]}
R11 = "http://ratings.shop:9080/ratings/1"


def _ok_rate(state, lo=0.85):
    rs, net = probe(state, "shop/sleep", R11, n=60)
    ok = sum(1 for r in rs if r["code"] == 200)
    bad = next((r for r in rs if r["code"] != 200), None)
    return ok >= lo * 60, f"{ok} of 60 requests succeeded (need {int(lo * 100)}%); first failure: HTTP {bad['code']} {bad['flags']} ({(bad.get('notes') or [''])[0]})" if bad else ""


def _bad_ejected(state):
    rs, net = probe(state, "shop/sleep", R11, n=60)
    bad_pod = state["cluster"]["pods"]["shop/ratings"][0]["name"]
    hits = net.pod_reqs.get(bad_pod, 0)
    return bad_pod in net.ejected and hits <= 8, f"the broken pod received {hits} requests and was {'ejected' if bad_pod in net.ejected else 'never ejected'}; it should be ejected after a few failures"


def _healthy_kept(state):
    rs, net = probe(state, "shop/sleep", R11, n=60)
    bad_pod = state["cluster"]["pods"]["shop/ratings"][0]["name"]
    wrong = sorted(net.ejected - {bad_pod})
    return not wrong, f"healthy pods were ejected after a single transient error ({len(wrong)} of 2): outlier detection is too sensitive"


LABS.register(
    "mesh-outlier-detection-too-sensitive",
    title="Outlier Detection Ejects Every Healthy Pod After One Error",
    ticket=("ratings works for a while and then every call returns `503 UH no healthy upstream`. One pod is really broken, the others only had a single hiccup. "
            "Tune outlier detection so the broken pod is ejected but healthy pods stay in the pool and at least 85% of calls succeed."),
    setup=_setup11,
    tasks=[
        ("success", "At least 85% of 60 calls succeed", "UH means every endpoint of the cluster is ejected.", _ok_rate),
        ("bad_out", "The broken pod is ejected after a few failures", "Outlier detection must stay enabled.", _bad_ejected),
        ("healthy_in", "Healthy pods are never ejected", "consecutive5xxErrors counts consecutive errors; maxEjectionPercent caps how many hosts can be out.", _healthy_kept),
        ("all", "Success rate, ejection of the bad pod and healthy pool all hold", "Re-run `curl --count 60`.", lambda st: p_all(_ok_rate, _bad_ejected, _healthy_kept)(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)


# ============================================================================================ 12. retry storm

VS12 = dedent("""\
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
        retries:
          attempts: 5
          retryOn: 5xx
    ---
    apiVersion: networking.istio.io/v1
    kind: VirtualService
    metadata:
      name: ratings
      namespace: shop
    spec:
      hosts:
      - ratings
      http:
      - route:
        - destination:
            host: ratings
        retries:
          attempts: 5
          retryOn: 5xx
    """)


def _setup12(state):
    w = _chain_world(reviews_calls=[{"host": "ratings", "port": 9080, "path": "/ratings/1"}], ratings={"bad_idx": [0, 1]})
    setup(state, w, {"retries.yaml": VS12}, SHOP_INJ, readonly={"environment.txt": note(w) + "\nratings is DOWN for maintenance (every pod answers 503), so page views fail whatever you do. "
                                                                                              "The goal is to stop the clients from making the outage worse: ratings must see at most 3 requests per page view.\n"})


def _fix12(files):
    new = VS12.split("---")[0]
    new = sub(new, "    retries:\n      attempts: 5\n      retryOn: 5xx\n", "")
    rat = sub(VS12.split("---", 1)[1], "attempts: 5", "attempts: 2")
    return {"files": {"retries.yaml": new + "---" + rat}, "commands": ["kubectl apply -f retries.yaml"]}


FIXES["mesh-retry-timeout-storm"] = _fix12
R12 = "http://productpage.shop:9080/productpage"


def _amp(state):
    rs, net = probe(state, "shop/sleep", R12, n=30)
    h = net.hits.get("ratings", 0)
    return h <= 3 * 30, f"ratings received {h} requests for 30 page views (limit 90): retries at two layers multiply (each layer makes up to 6 attempts)"


def _one_layer(state):
    net = mt.Net(state)
    att = {}
    for o in net.of("VirtualService"):
        for h in o["spec"].get("hosts", []):
            for r in o["spec"].get("http") or []:
                att[h] = max(att.get(h, 0), int((r.get("retries") or {}).get("attempts", 0)))
    ok = att.get("reviews", 0) == 0 and 1 <= att.get("ratings", 0) <= 2
    return ok, f"retries must remain at the layer next to ratings only (reviews attempts={att.get('reviews', 0)}, ratings attempts={att.get('ratings', 0)})"


LABS.register(
    "mesh-retry-timeout-storm",
    title="Retries at Every Layer Multiply the Load on a Failing Dependency",
    ticket=("ratings is down for maintenance and answers 503. Both VirtualServices retry five times on 5xx, so one page view hits ratings up to 36 times and "
            "the recovering pods are flattened. Stop the amplification (at most 3 requests to ratings per page view) but keep a modest retry where it helps: "
            "at the layer next to ratings only."),
    setup=_setup12,
    tasks=[
        ("amp", "ratings receives at most 3 requests per page view", "Count the layers that retry: attempts multiply across hops.", _amp),
        ("one_layer", "Only the VirtualService in front of ratings retries (1-2 attempts); reviews does not", "Retry at one layer, not at every layer.", _one_layer),
        ("all", "No amplification and a retry kept next to ratings", "Re-run the page probe.", lambda st: p_all(_amp, _one_layer)(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)


# ============================================================================================ 13. circuit breaker

DR13 = dedent("""\
    apiVersion: networking.istio.io/v1
    kind: DestinationRule
    metadata:
      name: reviews
      namespace: shop
    spec:
      host: reviews
      trafficPolicy:
        connectionPool:
          tcp:
            maxConnections: 1
          http:
            http1MaxPendingRequests: 1
    """)


def _setup13(state):
    w = _chain_world(reviews_replicas=3)
    setup(state, w, {"breaker.yaml": DR13}, SHOP_INJ, readonly={"environment.txt": note(w) + "\nNormal peak load is 20 concurrent calls; the breaker must still shed a flood of 500.\n"})


FIXES["mesh-circuitbreaker-maxconns-too-low"] = lambda files: {"files": {"breaker.yaml": sub(sub(files["breaker.yaml"], "maxConnections: 1", "maxConnections: 40"), "http1MaxPendingRequests: 1", "http1MaxPendingRequests: 40")},
                                                               "commands": ["kubectl apply -f breaker.yaml"]}


def _burst_ok(state):
    rs, _ = probe(state, "shop/sleep", R10, n=20, concurrent=20)
    bad = [r for r in rs if r["code"] != 200]
    return not bad, f"{len(bad)} of 20 concurrent calls failed (HTTP {bad[0]['code']} {bad[0]['flags']}: overflow of the connection pool)" if bad else ""


def _sheds(state):
    rs, _ = probe(state, "shop/sleep", R10, n=500, concurrent=500)
    shed = sum(1 for r in rs if r["flags"] == "UO")
    return shed > 0, "a flood of 500 concurrent calls is not shed at all: the circuit breaker must still protect reviews (set a finite limit)"


LABS.register(
    "mesh-circuitbreaker-maxconns-too-low",
    title="The Circuit Breaker Trips at Normal Load (503 UO)",
    ticket=("During the daily peak (about 20 concurrent calls) many calls to reviews fail with `503 UO`. The circuit breaker in the DestinationRule is far too small. "
            "Raise it so normal peaks pass but keep it finite so a flood is still shed."),
    setup=_setup13,
    tasks=[
        ("peak_ok", "20 concurrent calls all succeed", "UO means the connection pool overflowed: maxConnections + http1MaxPendingRequests.", _burst_ok),
        ("still_sheds", "A flood of 500 concurrent calls is still shed (UO)", "Removing the connection pool settings disables the protection.", _sheds),
        ("all", "Peak load passes and floods are shed", "Re-run both bursts.", lambda st: p_all(_burst_ok, _sheds)(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)
