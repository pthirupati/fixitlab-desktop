"""Service-mesh labs 21-27: JWT authentication, default-deny rollout, authorization operations, cross-namespace host names,
session affinity, canary rollback and admission-rejected manifests."""

from __future__ import annotations

from .mesh_labs import FIXES, LABS, LIMITATIONS, dedent, deploy, make_world, p_all, p_status, probe, sample_share, service, setup
from .mesh_labs_a import SHOP_INJ, analyze_clean, note, sub
from .mesh_labs_c import _all_resp, _orders_world


# ============================================================================================ 21. JWT authentication and authorization

TOKENS = {
    "tok-alice": {"iss": "https://idp.example.test", "sub": "alice", "aud": ["orders-api"]},
    "tok-batch-legacy": {"iss": "https://idp-legacy.example.test", "sub": "batch", "aud": ["orders-api"]},
    "tok-wrong-aud": {"iss": "https://idp.example.test", "sub": "mallory", "aud": ["billing-api"]},
    "tok-expired": {"iss": "https://idp.example.test", "sub": "alice", "aud": ["orders-api"], "expired": True},
    "tok-rogue": {"iss": "https://evil.example.test", "sub": "eve", "aud": ["orders-api"]},
}
TOKENS_TXT = dedent("""\
    # Test tokens of this lab (opaque strings: the model does not verify signatures).
    # Use:  curl -H "Authorization: Bearer <token>" http://orders.shop:8080/orders/1
    tok-alice          iss=https://idp.example.test         sub=alice    aud=orders-api
    tok-batch-legacy   iss=https://idp-legacy.example.test  sub=batch    aud=orders-api   (partner batch job, legacy IdP, migration until next quarter)
    tok-wrong-aud      iss=https://idp.example.test         sub=mallory  aud=billing-api
    tok-expired        iss=https://idp.example.test         sub=alice    aud=orders-api   (expired)
    tok-rogue          iss=https://evil.example.test        sub=eve      aud=orders-api
    """)
AUTH21 = dedent("""\
    apiVersion: security.istio.io/v1
    kind: RequestAuthentication
    metadata:
      name: orders-jwt
      namespace: shop
    spec:
      selector:
        matchLabels:
          app: orders
      jwtRules:
      - issuer: "https://idp.example.test/"
        audiences:
        - orders-api
        jwksUri: https://idp.example.test/.well-known/jwks.json
    """)


def _setup_jwt(state):
    w = _orders_world()
    setup(state, w, {"auth.yaml": AUTH21}, SHOP_INJ, tokens=TOKENS,
          readonly={"environment.txt": note(w) + "\nPolicy: orders accepts only requests that carry a valid token for audience orders-api from the main IdP (https://idp.example.test) "
                                                 "or, during the migration, the legacy IdP (https://idp-legacy.example.test). Requests without a token must be refused.\n",
                    "tokens.txt": TOKENS_TXT})


def _fix_jwt(files):
    a = dedent("""\
        apiVersion: security.istio.io/v1
        kind: RequestAuthentication
        metadata:
          name: orders-jwt
          namespace: shop
        spec:
          selector:
            matchLabels:
              app: orders
          jwtRules:
          - issuer: "https://idp.example.test"
            audiences:
            - orders-api
            jwksUri: https://idp.example.test/.well-known/jwks.json
          - issuer: "https://idp-legacy.example.test"
            audiences:
            - orders-api
            jwksUri: https://idp-legacy.example.test/.well-known/jwks.json
        ---
        apiVersion: security.istio.io/v1
        kind: AuthorizationPolicy
        metadata:
          name: orders-require-jwt
          namespace: shop
        spec:
          selector:
            matchLabels:
              app: orders
          action: ALLOW
          rules:
          - from:
            - source:
                requestPrincipals: ["*"]
        """)
    return {"files": {"auth.yaml": a}, "commands": ["kubectl apply -f auth.yaml"]}


FIXES["mesh-jwt-require-token-authorization"] = _fix_jwt
JO = "http://orders.shop:8080/orders/1"


def _bearer(tok):
    return {"Authorization": f"Bearer {tok}"}


_alice = lambda st: _all_resp("shop/sleep", JO, lambda r: r["code"] == 200, "a valid token of the main IdP is rejected", n=3, headers=_bearer("tok-alice"))(st)  # noqa: E731
_anon = lambda st: _all_resp("shop/sleep", JO, lambda r: r["code"] == 403, "a request without a token must be refused with 403", n=3)(st)  # noqa: E731


def _jwt_matrix(state):
    for tok, want, label in (("tok-batch-legacy", 200, "the legacy IdP token must be accepted during the migration"),
                             ("tok-wrong-aud", 401, "a token for another audience must be rejected with 401"),
                             ("tok-expired", 401, "an expired token must be rejected with 401"),
                             ("tok-rogue", 401, "a token of an unknown issuer must be rejected with 401")):
        rs, _ = probe(state, "shop/sleep", JO, headers=_bearer(tok), n=2)
        if any(r["code"] != want for r in rs):
            return False, f"{tok}: {label} (got HTTP {rs[0]['code']}: {rs[0]['body'] or rs[0]['flags']})"
    return True, ""


LABS.register(
    "mesh-jwt-require-token-authorization",
    title="orders Rejects Valid Tokens and Accepts Requests Without Any",
    ticket=("Customers with a valid token get `401 Jwt issuer is not configured`, while a request with no token at all is served. The partner batch job still uses the "
            "legacy IdP and will be migrated next quarter. Make orders accept valid tokens of both IdPs (audience orders-api), refuse requests without a token, "
            "and keep rejecting wrong-audience, expired and unknown-issuer tokens."),
    setup=_setup_jwt,
    tasks=[
        ("issuer", "A valid token of the main IdP (tok-alice) is accepted", "The 401 message names the issuer check: compare the issuer string in jwtRules with the token's iss (tokens.txt) character by character.", _alice),
        ("require", "A request without a token is refused (403)", "RequestAuthentication only rejects INVALID tokens; a request with no token passes it. Requiring one is the job of an AuthorizationPolicy on requestPrincipals.", _anon),
        ("matrix", "Legacy token accepted; wrong audience, expired and unknown issuer rejected (401)", "A second jwtRule can carry the legacy issuer; do not widen audiences or issuers beyond that.", _jwt_matrix),
        ("all", "Both IdPs work, no token is refused, bad tokens are rejected", "Test each token of tokens.txt with `curl -i -H 'Authorization: Bearer <token>'`.", lambda st: p_all(_alice, _anon, _jwt_matrix)(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS + ["JWTs are opaque lab tokens (tokens.txt): the model checks issuer, audience and expiry but no signature or JWKS fetch."],
)


# ============================================================================================ 22. default-deny rollout

def _zt_world():
    ds = [deploy("productpage", "shop", "productpage"), deploy("reviews", "shop", "reviews", replicas=2), deploy("ratings", "shop", "ratings"), deploy("sleep", "shop", "sleep")]
    sv = [service("productpage", "shop", "productpage", (9080,)), service("reviews", "shop", "reviews", (9080,)), service("ratings", "shop", "ratings", (9080,))]
    return make_world(ds, sv, {"shop": {}, "istio-system": {}})


DENY22 = dedent("""\
    apiVersion: security.istio.io/v1
    kind: AuthorizationPolicy
    metadata:
      name: allow-nothing
      namespace: shop
    spec: {}
    """)


def _setup_zt(state):
    w = _zt_world()
    setup(state, w, {"deny-all.yaml": DENY22, "allow.yaml": "# add the ALLOW policies here\n"}, SHOP_INJ,
          readonly={"environment.txt": note(w) + "\nAllowed flows: sleep -> productpage, productpage -> reviews, reviews -> ratings (all GET). Every other flow inside shop must stay denied.\n"})


def _fix_zt(files):
    def pol(name, app, sa):
        return dedent(f"""\
            apiVersion: security.istio.io/v1
            kind: AuthorizationPolicy
            metadata:
              name: {name}
              namespace: shop
            spec:
              selector:
                matchLabels:
                  app: {app}
              action: ALLOW
              rules:
              - from:
                - source:
                    principals: ["cluster.local/ns/shop/sa/{sa}"]
                to:
                - operation:
                    methods: ["GET"]
            """)
    t = "---\n".join([pol("productpage-from-sleep", "productpage", "sleep"), pol("reviews-from-productpage", "reviews", "productpage"),
                      pol("ratings-from-reviews", "ratings", "reviews")])
    return {"files": {"allow.yaml": t}, "commands": ["kubectl apply -f allow.yaml"]}


FIXES["mesh-authz-default-deny-rollout"] = _fix_zt
_zt_front = lambda st: p_status("shop/sleep", "http://productpage.shop:9080/productpage", label="sleep -> productpage")(st)  # noqa: E731
_zt_reviews = lambda st: p_status("shop/productpage", "http://reviews.shop:9080/reviews/1", label="productpage -> reviews")(st)  # noqa: E731
_zt_ratings = lambda st: p_status("shop/reviews", "http://ratings.shop:9080/ratings/1", label="reviews -> ratings")(st)  # noqa: E731


def _zt_denied(state):
    for src, url, label in (("shop/sleep", "http://reviews.shop:9080/reviews/1", "sleep -> reviews"), ("shop/sleep", "http://ratings.shop:9080/ratings/1", "sleep -> ratings"),
                            ("shop/productpage", "http://ratings.shop:9080/ratings/1", "productpage -> ratings"),
                            ("shop/reviews", "http://productpage.shop:9080/productpage", "reviews -> productpage")):
        rs, _ = probe(state, src, url)
        if rs[0]["code"] != 403:
            return False, f"{label} must stay denied (403) but got HTTP {rs[0]['code']}: the default-deny posture was widened"
    return True, ""


LABS.register(
    "mesh-authz-default-deny-rollout",
    title="Default Deny Went Live Without the Allow Rules",
    ticket=("A deny-all AuthorizationPolicy (allow-nothing) was rolled out to namespace shop and now every call returns `RBAC: access denied`. Do not remove it: "
            "add narrowly scoped ALLOW policies so that exactly sleep -> productpage, productpage -> reviews and reviews -> ratings work (GET only), "
            "and every other flow stays denied."),
    setup=_setup_zt,
    tasks=[
        ("front", "sleep reaches productpage", "An ALLOW policy applies to the workload its selector matches; the source is identified by its service account principal.", _zt_front),
        ("reviews", "productpage reaches reviews", "One policy per destination workload keeps the rules readable.", _zt_reviews),
        ("ratings", "reviews reaches ratings", "Principals look like cluster.local/ns/<namespace>/sa/<serviceaccount>.", _zt_ratings),
        ("deny", "All allowed flows work and every other flow is still denied", "Never use a wildcard principal or an empty rule to make the errors go away.",
         lambda st: p_all(_zt_front, _zt_reviews, _zt_ratings, _zt_denied)(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)


# ============================================================================================ 23. authorization: methods, paths, nesting

AUTHZ23 = dedent("""\
    apiVersion: security.istio.io/v1
    kind: AuthorizationPolicy
    metadata:
      name: orders-api
      namespace: shop
    spec:
      selector:
        matchLabels:
          app: orders
      action: ALLOW
      rules:
      - from:
        - source:
            principals: ["cluster.local/ns/shop/sa/checkout"]
        to:
        - operation:
            methods: ["post", "delete"]
            paths: ["/orders"]
      - to:
        - operation:
            methods: ["get"]
            paths: ["/orders"]
    """)


def _setup_ops(state):
    w = _orders_world()
    setup(state, w, {"authz.yaml": AUTHZ23}, SHOP_INJ,
          readonly={"environment.txt": note(w) + "\nOrders API: any workload in the mesh may GET /orders and /orders/<id>; only checkout may POST /orders and /orders/<id>; DELETE is not allowed for anyone.\n"})


def _fix_ops(files):
    t = dedent("""\
        apiVersion: security.istio.io/v1
        kind: AuthorizationPolicy
        metadata:
          name: orders-api
          namespace: shop
        spec:
          selector:
            matchLabels:
              app: orders
          action: ALLOW
          rules:
          - from:
            - source:
                principals: ["cluster.local/ns/shop/sa/checkout"]
            to:
            - operation:
                methods: ["POST"]
                paths: ["/orders", "/orders/*"]
          - to:
            - operation:
                methods: ["GET"]
                paths: ["/orders", "/orders/*"]
        """)
    return {"files": {"authz.yaml": t}, "commands": ["kubectl apply -f authz.yaml"]}


FIXES["mesh-authz-methods-paths-case"] = _fix_ops


def _op(src, method, path, want, label):
    def pred(state):
        rs, _ = probe(state, src, "http://orders.shop:8080" + path, method=method, n=2)
        bad = [r for r in rs if r["code"] != want]
        return not bad, f"{label}: expected HTTP {want}, got {rs[0]['code']} ({(rs[0].get('notes') or [''])[0]})" if bad else ""
    return pred


_ops_read = lambda st: p_all(_op("shop/sleep", "GET", "/orders/42", 200, "sleep GET /orders/42"), _op("shop/sleep", "GET", "/orders", 200, "sleep GET /orders"))(st)  # noqa: E731
_ops_write = lambda st: p_all(_op("shop/checkout", "POST", "/orders", 200, "checkout POST /orders"), _op("shop/checkout", "POST", "/orders/42", 200, "checkout POST /orders/42"),  # noqa: E731
                              _op("shop/sleep", "POST", "/orders", 403, "sleep POST /orders (not allowed)"))(st)
_ops_delete = lambda st: p_all(_op("shop/checkout", "DELETE", "/orders/42", 403, "checkout DELETE"), _op("shop/sleep", "DELETE", "/orders/42", 403, "sleep DELETE"))(st)  # noqa: E731

LABS.register(
    "mesh-authz-methods-paths-case",
    title="Nobody Can Read or Write Orders: Lowercase Methods and an Exact Path",
    ticket=("After the orders-api AuthorizationPolicy went live every call to /orders/<id> is denied with 403, even from checkout. The policy also lets checkout DELETE orders, "
            "which nobody may do. Required: everyone in the mesh may GET /orders and /orders/<id>; only checkout may POST them; DELETE is denied for all."),
    setup=_setup_ops,
    tasks=[
        ("read", "sleep can GET /orders and /orders/42", "HTTP methods in an operation are case-sensitive, and a path without * matches only itself.", _ops_read),
        ("write", "checkout can POST /orders and /orders/42; sleep cannot", "Two entries in one rule are ORed, the from and to blocks of a rule are ANDed.", _ops_write),
        ("delete", "DELETE is denied for everybody", "With an ALLOW policy, anything not listed is denied.", _ops_delete),
        ("all", "Read, write and delete behave as required", "`curl -X DELETE` from `kubectl exec` as checkout.", lambda st: p_all(_ops_read, _ops_write, _ops_delete)(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)


# ============================================================================================ 24. short host names across namespaces

def _xns_world():
    ds = [deploy("ratings-v1", "data", "ratings", "v1", 2), deploy("ratings-v2", "data", "ratings", "v2", 1), deploy("sleep", "shop", "sleep")]
    sv = [service("ratings", "data", "ratings", (9080,))]
    return make_world(ds, sv, {"shop": {}, "data": {}, "istio-system": {}})


VS24 = dedent("""\
    apiVersion: networking.istio.io/v1
    kind: VirtualService
    metadata:
      name: ratings
      namespace: shop
    spec:
      hosts:
      - ratings
      http:
      - match:
        - headers:
            x-canary:
              exact: "1"
        route:
        - destination:
            host: ratings
            subset: v2
      - route:
        - destination:
            host: ratings
            subset: v1
    ---
    apiVersion: networking.istio.io/v1
    kind: DestinationRule
    metadata:
      name: ratings
      namespace: shop
    spec:
      host: ratings
      subsets:
      - name: v1
        labels:
          version: v1
      - name: v2
        labels:
          version: v2
    """)


def _setup_xns(state):
    w = _xns_world()
    setup(state, w, {"routing.yaml": VS24}, {"shop": {"istio-injection": "enabled"}, "data": {"istio-injection": "enabled"}},
          readonly={"environment.txt": note(w) + "\nThe ratings service lives in namespace data; clients in shop call http://ratings.data:9080. Intent: default traffic -> v1, header x-canary: 1 -> v2.\n"})


def _fix_xns(files):
    t = files["routing.yaml"].replace("- ratings\n", "- ratings.data.svc.cluster.local\n").replace("host: ratings\n", "host: ratings.data.svc.cluster.local\n")
    return {"files": {"routing.yaml": t}, "commands": ["kubectl apply -f routing.yaml"]}


FIXES["mesh-virtualservice-short-host-cross-namespace"] = _fix_xns
RD = "http://ratings.data:9080/ratings/1"
_xns_canary = lambda st: _all_resp("shop/sleep", RD, lambda r: r["code"] == 200 and r["version"] == "v2", "x-canary: 1 must reach v2", n=6, headers={"x-canary": "1"})(st)  # noqa: E731
_xns_default = lambda st: sample_share("shop/sleep", RD, "v1", 100, 100, n=40, label="v1 for default traffic")(st)  # noqa: E731

LABS.register(
    "mesh-virtualservice-short-host-cross-namespace",
    title="The ratings VirtualService Is Ignored: Short Host Names Resolve to the Wrong Namespace",
    ticket=("The ratings canary rules do nothing: default traffic is spread over v1 and v2 and the x-canary header changes nothing. The VirtualService and DestinationRule "
            "live in namespace shop, the ratings service in namespace data. Make the routing take effect (default -> v1, x-canary: 1 -> v2)."),
    setup=_setup_xns,
    tasks=[
        ("canary", "Requests with x-canary: 1 reach v2", "A short host name in a VirtualService is expanded relative to the namespace of the VirtualService, not of the caller or of the service.", _xns_canary),
        ("default", "All other requests (40 of 40) go to v1", "Hosts in the VirtualService and in its destinations are both expanded that way.", _xns_default),
        ("analyze", "istioctl analyze reports no missing host or subset", "`istioctl analyze -n shop` names the host it cannot find.",
         lambda st: analyze_clean("shop", ("IST0101", "IST0173"))(st)),
        ("all", "Canary header, default routing and a clean analysis", "Use the fully qualified name <service>.<namespace>.svc.cluster.local.", lambda st: p_all(_xns_canary, _xns_default, analyze_clean("shop", ("IST0101", "IST0173")))(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)


# ============================================================================================ 25. session affinity (consistent hash)

def _cart_world():
    ds = [deploy("cart", "shop", "cart", replicas=3), deploy("sleep", "shop", "sleep")]
    sv = [service("cart", "shop", "cart", (8080,))]
    return make_world(ds, sv, {"shop": {}, "istio-system": {}})


DR25 = dedent("""\
    apiVersion: networking.istio.io/v1
    kind: DestinationRule
    metadata:
      name: cart
      namespace: shop
    spec:
      host: cart
      trafficPolicy:
        loadBalancer:
          consistentHash:
            httpHeaderName: x-user-id
    """)


def _setup_hash(state):
    w = _cart_world()
    setup(state, w, {"affinity.yaml": DR25}, SHOP_INJ,
          readonly={"environment.txt": note(w) + "\nThe cart keeps a user's basket in memory: all requests of one user (header x-user) must reach the same cart pod, while different users spread over the pods.\n"})


def _fix_hash(files):
    return {"files": {"affinity.yaml": sub(files["affinity.yaml"], "x-user-id", "x-user")}, "commands": ["kubectl apply -f affinity.yaml"]}


FIXES["mesh-destinationrule-consistent-hash-affinity"] = _fix_hash
CART = "http://cart.shop:8080/cart"


def _sticky(state):
    for u in ("alice", "bob"):
        rs, _ = probe(state, "shop/sleep", CART, headers={"x-user": u}, n=12)
        pods = {r["pod"] for r in rs}
        if len(pods) != 1:
            return False, f"user {u}'s 12 requests were served by {len(pods)} different cart pods (they must all reach the same one)"
    return True, ""


def _spread(state):
    pods = set()
    for i in range(12):
        rs, _ = probe(state, "shop/sleep", CART, headers={"x-user": f"user-{i}"})
        pods.add(rs[0]["pod"])
    return len(pods) >= 2, f"12 different users all landed on {len(pods)} pod: hashing must spread users over the pods"


LABS.register(
    "mesh-destinationrule-consistent-hash-affinity",
    title="A User's Basket Jumps Between Cart Pods",
    ticket=("Users lose their basket: successive requests of one user (header x-user) are served by different cart pods. A DestinationRule with consistent-hash load balancing "
            "exists, but it does not pin anybody. Make each user stick to one pod while different users still spread over the pods."),
    setup=_setup_hash,
    tasks=[
        ("sticky", "12 requests of the same user always reach the same pod", "Consistent hashing needs a key present on the request: compare the header name in the rule with what clients send.", _sticky),
        ("spread", "12 different users are spread over more than one pod", "Do not pin by something every request shares.", _spread),
        ("all", "Sticky per user and balanced across users", "`curl --count 12 -H 'x-user: alice'` from sleep.", lambda st: p_all(_sticky, _spread)(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS + ["Consistent hashing is modelled as a stable hash of the key modulo the number of live endpoints (no ring)."],
)


# ============================================================================================ 26. canary rollback

def _rb_world():
    ds = [deploy("reviews-v1", "shop", "reviews", "v1", 2), deploy("reviews-v2", "shop", "reviews", "v2", 2, behavior={"bad_idx": [0, 1]}), deploy("sleep", "shop", "sleep")]
    sv = [service("reviews", "shop", "reviews", (9080,))]
    return make_world(ds, sv, {"shop": {}, "istio-system": {}})


VS26 = dedent("""\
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
          weight: 50
        - destination:
            host: reviews
            subset: v2
          weight: 50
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
      - name: v2
        labels:
          version: v2
    """)


def _setup_rb(state):
    w = _rb_world()
    setup(state, w, {"routing.yaml": VS26}, SHOP_INJ,
          readonly={"environment.txt": note(w) + "\nIncident: reviews v2 (50% of traffic) answers 503. Keep v2 deployed and its subset defined so engineers can debug it with the header x-debug: 1.\n"})


def _fix_rb(files):
    t = dedent("""\
        apiVersion: networking.istio.io/v1
        kind: VirtualService
        metadata:
          name: reviews
          namespace: shop
        spec:
          hosts:
          - reviews
          http:
          - match:
            - headers:
                x-debug:
                  exact: "1"
            route:
            - destination:
                host: reviews
                subset: v2
          - route:
            - destination:
                host: reviews
                subset: v1
        """)
    return {"files": {"routing.yaml": t + "---" + files["routing.yaml"].split("---", 1)[1]}, "commands": ["kubectl apply -f routing.yaml"]}


FIXES["mesh-canary-rollback-incident"] = _fix_rb
_rb_ok = lambda st: _all_resp("shop/sleep", "http://reviews.shop:9080/reviews/1", lambda r: r["code"] == 200, "users still get errors", n=100)(st)  # noqa: E731
_rb_no_v2 = lambda st: sample_share("shop/sleep", "http://reviews.shop:9080/reviews/1", "v1", 100, 100, n=100, label="v1 for default traffic")(st)  # noqa: E731


def _rb_debug(state):
    rs, _ = probe(state, "shop/sleep", "http://reviews.shop:9080/reviews/1", headers={"x-debug": "1"}, n=6)
    bad = [r for r in rs if r["version"] != "v2"]
    return not bad, "requests with x-debug: 1 must still reach a v2 pod (the failing release stays available for debugging)"


LABS.register(
    "mesh-canary-rollback-incident",
    title="Roll Back the Broken Canary Without Deleting It",
    ticket=("Half of the users get 503 since reviews v2 went to 50%. Send all normal traffic back to v1 now, but do not delete v2 or its subset: engineers need to reach it "
            "with the request header x-debug: 1 to find the bug."),
    setup=_setup_rb,
    tasks=[
        ("recover", "100 normal requests all succeed", "The 503 comes from the application on v2; the mesh is routing as configured.", _rb_ok),
        ("no_v2", "No normal request reaches v2", "Weights only matter for the rule that matches the request.", _rb_no_v2),
        ("debug", "Requests with x-debug: 1 still reach v2", "A header match placed before the default route.", _rb_debug),
        ("all", "Users are healthy and v2 is still debuggable", "Keep the DestinationRule subsets as they are.", lambda st: p_all(_rb_ok, _rb_no_v2, _rb_debug, analyze_clean("shop", ("IST0101", "IST0173")))(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)


# ============================================================================================ 27. manifest rejected by admission

RAW27 = dedent("""\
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
          weight: 70
        - destination:
            host: reviews
            subset: v2
          weight: 20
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
      - name: v2
        labels:
          version: v2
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
        retrys:
          attempts: 3
          perTryTimeout: 2 s
          retryOn: 5xx,gateway-errors
    """)


def _flaky_world():
    ds = [deploy("reviews-v1", "shop", "reviews", "v1", 2), deploy("reviews-v2", "shop", "reviews", "v2", 1), deploy("ratings", "shop", "ratings", replicas=2, behavior={"fail_every": 3}),
          deploy("sleep", "shop", "sleep")]
    sv = [service("reviews", "shop", "reviews", (9080,)), service("ratings", "shop", "ratings", (9080,))]
    return make_world(ds, sv, {"shop": {}, "istio-system": {}})


def _setup_adm(state):
    w = _flaky_world()
    setup(state, w, {"routing.yaml": RAW27}, SHOP_INJ, raw=("routing.yaml",),
          readonly={"environment.txt": note(w) + "\nIntent: reviews 80% v1 / 20% v2. ratings is flaky (every third request to a pod answers 503): retry up to 3 times on 5xx so users do not see it.\n"})


def _fix_adm(files):
    t = files["routing.yaml"].replace("weight: 70", "weight: 80").replace("retrys:", "retries:").replace("perTryTimeout: 2 s", "perTryTimeout: 2s").replace("retryOn: 5xx,gateway-errors", "retryOn: 5xx,gateway-error")
    return {"files": {"routing.yaml": t}, "commands": ["kubectl apply -f routing.yaml"]}


FIXES["mesh-manifest-rejected-by-admission"] = _fix_adm
_adm_applied = lambda st: (all(k in st["objs"] for k in ("VirtualService/shop/reviews", "DestinationRule/shop/reviews", "VirtualService/shop/ratings")),  # noqa: E731
                           "routing.yaml was not applied: `kubectl apply -f routing.yaml` is rejected by admission; fix what it reports, one object at a time")
_adm_split = lambda st: sample_share("shop/sleep", "http://reviews.shop:9080/reviews/1", "v2", 15, 25, label="the v2 canary")(st)  # noqa: E731
_adm_retry = lambda st: _all_resp("shop/sleep", "http://ratings.shop:9080/ratings/1", lambda r: r["code"] == 200, "ratings calls still fail: retries on 5xx are not effective", n=60)(st)  # noqa: E731

LABS.register(
    "mesh-manifest-rejected-by-admission",
    title="kubectl apply Is Rejected: Typos, Weights, Durations and Retry Conditions",
    ticket=("routing.yaml (reviews split 80/20 and retries for the flaky ratings service) is rejected by the Istio admission webhook, so nothing is applied. "
            "Fix every problem the webhook reports and apply the file, then prove the split is about 80/20 and that users no longer see the flaky ratings."),
    setup=_setup_adm,
    tasks=[
        ("applied", "The manifest is accepted and all three objects exist", "Read each error: strict decoding errors (unknown fields) come first, then semantic validation.", _adm_applied),
        ("split", "reviews v2 answers 15-25% of 100 requests, none fail", "Destination weights of a route must add up to 100.", lambda st: p_all(_adm_applied, _adm_split)(st)),
        ("retries", "60 calls to ratings all succeed", "retries needs attempts, a valid perTryTimeout duration such as 2s and valid retryOn conditions (see the Envoy list: 5xx, gateway-error, ...).", lambda st: p_all(_adm_applied, _adm_retry)(st)),
        ("all", "Applied, split correct and ratings errors hidden", "`istioctl analyze -n shop` should be clean.", lambda st: p_all(_adm_applied, _adm_split, _adm_retry, analyze_clean("shop", ("IST0101", "IST0173")))(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)
